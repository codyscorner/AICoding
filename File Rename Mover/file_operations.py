"""File operation classes for File Rename Mover application"""

import errno
import os
import shutil
import stat
import hashlib
import uuid
from collections import Counter
from enum import Enum
from typing import Callable, Dict, List, Optional, Pattern, Set, Tuple
from dataclasses import dataclass, field

from sorting import FileSorter, SortBy, SortOrder
from rename_patterns import RenamePattern, NumberingPattern
from folder_organization import FolderOrganizer, FolderStructure
from file_dates import copy_creation_date, read_file_datetime
from filename_rules import INVALID_FILENAME_CHARS, RESERVED_NAMES, invalid_filename_reason
from undo_log import UndoLog

# A copy to another drive is written as ~frm_<id>.partial next to its destination
# and only given its real name once it is complete and checked. Anything with
# this name is an unfinished copy from an interrupted run, never a real file.
TEMP_PREFIX = "~frm_"
TEMP_SUFFIX = ".partial"

# What to do when a pattern without a counter gives a file a name that is
# already in use (by another file in the same run, or in the destination)
NAME_CLASH_NUMBER = "number"   # add _2, _3 ... until the name is free
NAME_CLASH_SKIP = "skip"       # leave that file where it is
NAME_CLASH_STOP = "stop"       # move nothing until the pattern is changed
NAME_CLASH_CHOICES = (NAME_CLASH_NUMBER, NAME_CLASH_SKIP, NAME_CLASH_STOP)

# Notes on a plan item whose name is in use, so the summary can tell the two apart
IN_RUN = "another file in this run gets this same name"
IN_DEST = "this name already exists in the destination"


def human_size(size: int) -> str:
    """A byte count in plain words: 512 bytes, 3.2 MB, 1.08 GB."""
    size = max(0, int(size))
    if size < 1024:
        return f"{size} bytes"
    value = float(size)
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024.0
        if value < 1024.0 or unit == "TB":
            break
    if unit == "GB" or unit == "TB":
        return f"{value:.2f} {unit}"
    return f"{value:.1f} {unit}" if value < 100 else f"{value:.0f} {unit}"


@dataclass
class FileOperationResult:
    """Result of a file operation"""
    success: bool
    source_file: str
    destination_file: Optional[str] = None
    error_message: Optional[str] = None


class PlanStatus(Enum):
    """What the plan intends for one source file"""
    MOVE = "move"        # will be moved / renamed to new_name
    KEEP = "keep"        # already named the way the pattern names files; left alone
    CLASH = "clash"      # another file in the same run would get the same name
    TAKEN = "taken"      # the name already exists in the destination
    INVALID = "invalid"  # the pattern produced a name Windows cannot use
    ERROR = "error"      # the file could not be worked out at all


@dataclass
class PlanItem:
    """One source file and what is planned for it"""
    source_name: str
    source_path: str
    status: PlanStatus
    dest_dir: str = ""
    new_name: str = ""
    subfolder: str = ""
    note: str = ""
    size: int = 0            # bytes, for the free-space check

    @property
    def shown_path(self) -> str:
        """New name with its subfolder, as shown to the user."""
        return os.path.join(self.subfolder, self.new_name) if self.subfolder else self.new_name


@dataclass
class RenamePlan:
    """
    Everything a run would do, worked out before any file is touched.

    Preview shows it and Move and Rename carries it out, so the two can never
    disagree.
    """
    source_folder: str
    dest_folder: str
    extension: str
    base_name: str
    items: List[PlanItem] = field(default_factory=list)
    highest_existing: int = 0
    leftover_temp_files: List[str] = field(default_factory=list)
    # Free-space check, only for a move to another drive (a move within one
    # drive is a rename and takes no room)
    cross_drive: bool = False
    space_needed: int = 0                 # bytes the planned moves add up to
    space_free: Optional[int] = None      # bytes free on the destination drive (None: unknown)
    dest_drive: str = ""                  # "D:" or "\\\\nas\\share", for the message

    def with_status(self, status: PlanStatus) -> List[PlanItem]:
        return [item for item in self.items if item.status is status]

    @property
    def moves(self) -> List[PlanItem]:
        return self.with_status(PlanStatus.MOVE)

    @property
    def kept(self) -> List[PlanItem]:
        return self.with_status(PlanStatus.KEEP)

    @property
    def clashes(self) -> List[PlanItem]:
        return self.with_status(PlanStatus.CLASH)

    @property
    def taken(self) -> List[PlanItem]:
        return self.with_status(PlanStatus.TAKEN)

    @property
    def invalid(self) -> List[PlanItem]:
        return self.with_status(PlanStatus.INVALID)

    @property
    def errors(self) -> List[PlanItem]:
        return self.with_status(PlanStatus.ERROR)

    @property
    def blocking_reason(self) -> Optional[str]:
        """
        Why this plan must not be carried out at all, or None when it may run.

        A name Windows cannot use, or one name wanted by several files, means
        the pattern itself is wrong, so nothing is moved until it is fixed.
        Files whose name is merely taken already are skipped one by one instead.
        """
        invalid = self.invalid
        if invalid:
            first = invalid[0]
            more = f" {len(invalid) - 1} more file(s) have the same problem." if len(invalid) > 1 else ""
            return (
                f"{first.source_name} would be named \"{first.new_name}\", "
                f"which Windows cannot use because {first.note}.{more}"
            )

        in_run = [i for i in self.clashes if i.note != IN_DEST]
        in_dest = [i for i in self.clashes if i.note == IN_DEST]
        reasons = []
        if in_run:
            groups = Counter((os.path.normcase(i.dest_dir), i.new_name.lower()) for i in in_run)
            (_folder, name_key), size = groups.most_common(1)[0]
            example = next(i.new_name for i in in_run if i.new_name.lower() == name_key)
            reasons.append(
                f"{len(in_run)} files would be given a name that another file in this run "
                f"also gets. For example, {size} files would all be named {example}."
            )
        if in_dest:
            reasons.append(
                f"{len(in_dest)} file(s) would be given a name that already exists in the "
                f"destination, for example {in_dest[0].shown_path}."
            )
        if reasons:
            return " ".join(reasons)

        if self.space_short:
            return self.space_short

        return None

    @property
    def space_short(self) -> Optional[str]:
        """Why the destination drive cannot take the files, or None when it can (or it is unknown)."""
        if not self.cross_drive or self.space_free is None or not self.moves:
            return None
        if self.space_needed <= self.space_free:
            return None
        drive = self.dest_drive or self.dest_folder
        return (
            f"The {len(self.moves)} file(s) to move need {human_size(self.space_needed)}, "
            f"but the destination drive ({drive}) has only {human_size(self.space_free)} free."
        )

    @property
    def space_line(self) -> Optional[str]:
        """One line about room on the destination drive, for a move to another drive."""
        if not self.cross_drive or not self.moves:
            return None
        free = "unknown" if self.space_free is None else human_size(self.space_free)
        return (
            f"Moving to another drive: the files need {human_size(self.space_needed)}; "
            f"{free} free on {self.dest_drive or 'the destination drive'}"
        )


@dataclass
class _PlanState:
    """Look-ups shared by every file while one plan is being built"""
    listings: Dict[str, Set[str]] = field(default_factory=dict)            # folder -> names already on disk
    planned: Dict[str, Dict[str, PlanItem]] = field(default_factory=dict)  # folder -> names given out in this plan
    in_place: Dict[str, bool] = field(default_factory=dict)                # folder -> is it the source folder?


@dataclass
class RunOutcome:
    """What a Move and Rename run did, for the summary shown to the user"""
    plan: Optional[RenamePlan] = None
    results: List[FileOperationResult] = field(default_factory=list)
    blocked: Optional[str] = None     # nothing was moved, and why
    stopped: Optional[str] = None     # an unexpected error ended the run early
    cancelled: bool = False

    @property
    def found(self) -> int:
        """Files with the chosen extension in the source folder."""
        return len(self.plan.items) if self.plan else 0

    @property
    def moved(self) -> int:
        return sum(1 for r in self.results if r.success)

    @property
    def kept(self) -> int:
        """Files left alone because they already fit the pattern."""
        return len(self.plan.kept) if self.plan else 0

    @property
    def failed(self) -> int:
        """Files that should have been moved but were not."""
        skipped = len(self.plan.taken) + len(self.plan.errors) if self.plan else 0
        return sum(1 for r in self.results if not r.success) + skipped

    @property
    def first_error(self) -> Optional[str]:
        """The first reason a file was not moved, in plain words."""
        for r in self.results:
            if not r.success:
                return f"{r.source_file}: {r.error_message}"
        if self.plan:
            for item in self.plan.taken:
                if item.note == IN_RUN:
                    return f"{item.source_name}: another file in this run also gets the name {item.shown_path}"
                return f"{item.source_name}: the name {item.shown_path} already exists in the destination"
            for item in self.plan.errors:
                return f"{item.source_name}: {item.note}"
        return None


@dataclass
class UndoOutcome:
    """What "Undo last run" did"""
    results: List[FileOperationResult] = field(default_factory=list)   # one per move put back (or not)
    remaining: List[Tuple[str, str]] = field(default_factory=list)     # (from, to) still not put back
    removed_dirs: List[str] = field(default_factory=list)              # empty folders the run had made
    cancelled: bool = False

    @property
    def put_back(self) -> int:
        return sum(1 for r in self.results if r.success)

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if not r.success)

    @property
    def first_error(self) -> Optional[str]:
        for r in self.results:
            if not r.success:
                return f"{r.source_file}: {r.error_message}"
        return None


class FileValidator:
    """Validates file operations and inputs"""

    # Invalid characters for Windows filenames
    INVALID_FILENAME_CHARS = INVALID_FILENAME_CHARS

    @staticmethod
    def validate_extension(extension: str) -> str:
        """
        Validate and normalize file extension

        Args:
            extension: File extension to validate

        Returns:
            Normalized extension with leading dot

        Raises:
            ValueError: If extension is empty or contains invalid characters
        """
        extension = extension.strip()
        if not extension:
            raise ValueError("Extension cannot be empty")

        if not extension.startswith('.'):
            extension = '.' + extension

        # Check for invalid characters (excluding the dot)
        ext_without_dot = extension[1:]
        if any(char in FileValidator.INVALID_FILENAME_CHARS for char in ext_without_dot):
            raise ValueError(f"Extension contains invalid characters: {extension}")

        return extension

    @staticmethod
    def validate_folder_exists(folder_path: str) -> None:
        """
        Validate that a folder exists

        Args:
            folder_path: Path to validate

        Raises:
            ValueError: If folder doesn't exist
        """
        if not os.path.exists(folder_path):
            raise ValueError(f"Folder does not exist: {folder_path}")

    @staticmethod
    def validate_rename_pattern(pattern: str) -> None:
        """
        Validate rename pattern (base name)

        Args:
            pattern: Pattern to validate

        Raises:
            ValueError: If pattern is empty, contains invalid characters, or has path traversal
        """
        if not pattern.strip():
            raise ValueError("Rename pattern cannot be empty")

        pattern = pattern.strip()

        # Check for path traversal attempts
        if '..' in pattern:
            raise ValueError("Rename pattern cannot contain '..' (path traversal)")

        # Check for path separators
        if '/' in pattern or '\\' in pattern:
            raise ValueError("Rename pattern cannot contain path separators (/ or \\)")

        # Check for other invalid filename characters
        invalid_chars = set(FileValidator.INVALID_FILENAME_CHARS) - {'/', '\\'}  # Already checked
        if any(char in invalid_chars for char in pattern):
            invalid_found = [char for char in pattern if char in invalid_chars]
            raise ValueError(f"Rename pattern contains invalid characters: {', '.join(invalid_found)}")

        # Check for reserved Windows names
        if pattern.upper() in RESERVED_NAMES:
            raise ValueError(f"Rename pattern cannot be a reserved Windows name: {pattern}")


class FileScanner:
    """Scans directories for files matching criteria"""

    @staticmethod
    def get_files_with_extension(folder_path: str, extension: str) -> List[str]:
        """
        Get all files in a folder with a specific extension

        Only real files are returned. A sub-folder whose name happens to end in
        the extension (``album.png``) is not a file to rename.

        Args:
            folder_path: Path to scan
            extension: File extension to match (with or without dot)

        Returns:
            List of filenames matching the extension

        Raises:
            OSError: If folder cannot be read
        """
        if not extension.startswith('.'):
            extension = '.' + extension
        wanted = extension.lower()

        files = []
        with os.scandir(folder_path) as entries:
            for entry in entries:
                if not entry.name.lower().endswith(wanted):
                    continue
                try:
                    if not entry.is_file():
                        continue
                except OSError:
                    continue
                files.append(entry.name)

        return files

    @staticmethod
    def get_extension_counts(folder_path: str) -> List[tuple[str, int]]:
        """
        Count the file extensions present directly inside a folder (not recursive)

        Args:
            folder_path: Folder to scan

        Returns:
            List of (extension, count) tuples, extension lower-cased with its leading
            dot, most common first then alphabetical. Files without an extension are
            ignored. Empty list if the folder cannot be read.
        """
        counts: dict[str, int] = {}
        try:
            with os.scandir(folder_path) as entries:
                for entry in entries:
                    if not entry.is_file():
                        continue
                    ext = os.path.splitext(entry.name)[1].lower()
                    if ext and ext != '.':
                        counts[ext] = counts.get(ext, 0) + 1
        except OSError:
            return []
        return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))

    @staticmethod
    def find_highest_counter(
        folder_path: str,
        name_regex: Optional[Pattern[str]]
    ) -> Tuple[int, List[str]]:
        """
        Walk a destination tree once and report what is already there

        Args:
            folder_path: Folder to scan (with all its sub-folders)
            name_regex: Regex of the names the current pattern produces, its
                counter captured as group ``n``; None when the pattern has no counter

        Returns:
            Tuple of (highest counter among the matching names, 0 if none;
            unfinished temp files left behind by an interrupted run)
        """
        highest = 0
        leftovers: List[str] = []

        try:
            for root, _dirs, files in os.walk(folder_path):
                for filename in files:
                    if filename.startswith(TEMP_PREFIX) and filename.endswith(TEMP_SUFFIX):
                        leftovers.append(os.path.join(root, filename))
                        continue
                    if name_regex is None:
                        continue
                    match = name_regex.match(filename)
                    if match:
                        highest = max(highest, int(match.group('n')))
        except OSError:
            pass

        return highest, leftovers


class FileRenamer:
    """Handles file renaming and moving operations"""

    def __init__(
        self,
        status_callback: Optional[Callable[[str], None]] = None,
        progress_callback: Optional[Callable[[int, int, str], None]] = None,
        rename_pattern: Optional[RenamePattern] = None,
        sort_by: SortBy = SortBy.NAME,
        sort_order: SortOrder = SortOrder.ASCENDING,
        folder_structure: FolderStructure = FolderStructure.FLAT,
        verify_hash: bool = False,
        cancel_check: Optional[Callable[[], bool]] = None,
        base_name_folder: bool = False,
        counter_start: int = 1,
        name_clash: str = NAME_CLASH_NUMBER,
        undo_log: Optional[UndoLog] = None
    ):
        """
        Initialize the file renamer

        Args:
            status_callback: Optional callback function for status updates
            progress_callback: Optional callback for progress updates (current, total, filename)
            rename_pattern: Rename pattern to use (default: NumberingPattern)
            sort_by: Field to sort files by
            sort_order: Sort order (ascending or descending)
            folder_structure: Folder organization structure
            verify_hash: Whether to verify file integrity with hash after copy
            cancel_check: Optional callable returning True when operation should abort
            base_name_folder: If True, files go into a ``<base_name>`` folder inside
                the destination, in front of any date structure
                (``dest/<base_name>/YYYY/MM/DD``)
            counter_start: Lowest number the counter may start at. Numbering
                still continues after the highest number already in the
                destination when that is higher.
            name_clash: What to do when a pattern without a counter gives a
                file a name that is already in use: NAME_CLASH_NUMBER adds
                _2, _3 ... until it is free; NAME_CLASH_SKIP leaves the file
                where it is; NAME_CLASH_STOP moves nothing at all
            undo_log: Where every completed move is written down, so the run
                can be undone later; None keeps no record
        """
        self.undo_log = undo_log
        self.status_callback = status_callback
        self.progress_callback = progress_callback
        self.cancel_check = cancel_check
        self.validator = FileValidator()
        self.scanner = FileScanner()
        self.rename_pattern = rename_pattern or NumberingPattern()
        self.sort_by = sort_by
        self.sort_order = sort_order
        self.folder_structure = folder_structure
        self.verify_hash = verify_hash
        self.base_name_folder = base_name_folder
        self.counter_start = max(1, int(counter_start or 1))
        self.name_clash = name_clash if name_clash in NAME_CLASH_CHOICES else NAME_CLASH_NUMBER
        self._created_warned = False  # the "date created" note is shown once per renamer
        self.sorter = FileSorter()
        self.organizer = FolderOrganizer()

    def _counter_scan_root(self, dest_folder: str, base_name: str) -> str:
        """
        Folder whose tree is scanned for files this pattern has already named.

        With the base-name folder option on, only ``dest/<base_name>`` is scanned so
        a large shared destination (e.g. a NAS root) is not walked in full.
        """
        if self.base_name_folder:
            return os.path.join(dest_folder, base_name)
        return dest_folder

    def _subfolder_for(self, source_path: str, base_name: str) -> str:
        """Relative subfolder (base-name folder + date structure) for a file."""
        return self.organizer.get_destination_subfolder(
            source_path,
            self.folder_structure,
            use_file_date=True,
            base_name_folder=base_name if self.base_name_folder else None
        )

    def _log_status(self, message: str) -> None:
        """Log status message if callback is set"""
        if self.status_callback:
            self.status_callback(message)

    def _report_progress(self, current: int, total: int, filename: str) -> None:
        """Report progress if callback is set"""
        if self.progress_callback:
            self.progress_callback(current, total, filename)

    def _calculate_file_hash(self, file_path: str, chunk_size: int = 1024 * 1024) -> str:
        """
        Calculate MD5 hash of a file

        Args:
            file_path: Path to the file
            chunk_size: Size of chunks to read (default 1 MB)

        Returns:
            MD5 hash as hex string
        """
        hash_md5 = hashlib.md5(usedforsecurity=False)
        with open(file_path, 'rb') as f:
            for chunk in iter(lambda: f.read(chunk_size), b''):
                hash_md5.update(chunk)
        return hash_md5.hexdigest()

    # ── planning ─────────────────────────────────────────────────────────────

    @staticmethod
    def _same_folder(first: str, second: str) -> bool:
        """True when both paths are the same directory (the second one exists)."""
        try:
            if os.path.isdir(first) and os.path.isdir(second):
                return os.path.samefile(first, second)
        except OSError:
            pass
        return os.path.normcase(os.path.abspath(first)) == os.path.normcase(os.path.abspath(second))

    @staticmethod
    def _existing_ancestor(path: str) -> str:
        """``path`` or its nearest parent that exists (the destination may not exist yet)."""
        current = os.path.abspath(path)
        while not os.path.exists(current):
            parent = os.path.dirname(current)
            if parent == current:
                break
            current = parent
        return current

    @staticmethod
    def _same_drive(first: str, second: str) -> bool:
        """
        True when both paths are on one volume, so a move is a plain rename.

        The volume is compared by ``st_dev`` (on Windows, the volume serial
        number), which also tells apart two folders that only look alike, such
        as a mapped drive and its UNC path. When that cannot be read, the drive
        letters decide.
        """
        a = FileRenamer._existing_ancestor(first)
        b = FileRenamer._existing_ancestor(second)
        try:
            dev_a, dev_b = os.stat(a).st_dev, os.stat(b).st_dev
            if dev_a and dev_b:
                return dev_a == dev_b
        except OSError:
            pass
        return os.path.normcase(os.path.splitdrive(a)[0]) == os.path.normcase(os.path.splitdrive(b)[0])

    @staticmethod
    def _free_space(folder: str) -> Optional[int]:
        """Bytes free on the drive that holds ``folder``, or None when it cannot be read."""
        try:
            return shutil.disk_usage(FileRenamer._existing_ancestor(folder)).free
        except OSError:
            return None

    @staticmethod
    def _drive_name(folder: str) -> str:
        """``D:`` or ``\\\\nas\\share`` for a message; the folder itself when there is no drive part."""
        drive = os.path.splitdrive(os.path.abspath(folder))[0]
        return drive or folder

    def _check_space(self, plan: RenamePlan) -> None:
        """Add up what a move to another drive needs and what the drive has."""
        if self._same_drive(plan.source_folder, plan.dest_folder):
            return
        plan.cross_drive = True
        plan.dest_drive = self._drive_name(plan.dest_folder)
        plan.space_needed = sum(item.size for item in plan.moves)
        plan.space_free = self._free_space(plan.dest_folder)

    @staticmethod
    def _names_in(folder: str, listings: Dict[str, Set[str]]) -> Set[str]:
        """Lower-cased names already in ``folder`` (read once per plan; empty if it does not exist)."""
        key = os.path.normcase(os.path.abspath(folder))
        if key not in listings:
            try:
                with os.scandir(folder) as entries:
                    listings[key] = {entry.name.lower() for entry in entries}
            except OSError:
                listings[key] = set()
        return listings[key]

    def build_plan(
        self,
        source_folder: str,
        dest_folder: str,
        extension: str,
        base_name: str
    ) -> RenamePlan:
        """
        Work out what a run would do to every file, without touching any of them

        Every new name is decided here, in one pass over the whole batch:

        - a file that is already named by the pattern and already sits in its
          destination folder is left alone (re-running in place does not renumber);
        - numbering continues after the highest number the pattern has already
          used in the destination, and never reuses a name that is taken;
        - a name Windows cannot use, or one name wanted by two files, is marked
          so the run can refuse to start.

        Args:
            source_folder: Source folder path
            dest_folder: Destination folder path
            extension: File extension to process
            base_name: Base name for renaming files

        Returns:
            RenamePlan listing every matching source file and its fate

        Raises:
            ValueError: If validation fails
            OSError: If the source folder cannot be read
        """
        self.validator.validate_folder_exists(source_folder)
        extension = self.validator.validate_extension(extension)
        # The Base Name is only needed when a name or a folder is built from it.
        # A Custom Pattern that never uses it can leave the box empty; anything
        # typed there is still checked.
        if base_name.strip() or self.rename_pattern.uses_base_name or self.base_name_folder:
            self.validator.validate_rename_pattern(base_name)

        plan = RenamePlan(
            source_folder=source_folder,
            dest_folder=dest_folder,
            extension=extension,
            base_name=base_name
        )

        source_files = self.scanner.get_files_with_extension(source_folder, extension)
        if not source_files:
            return plan

        sorted_files = self.sorter.sort_files(
            source_folder,
            source_files,
            self.sort_by,
            self.sort_order
        )

        pattern = self.rename_pattern
        name_regex = pattern.name_regex(base_name, extension)

        # Continue after the highest number this pattern has already used
        scan_root = self._counter_scan_root(dest_folder, base_name)
        plan.highest_existing, plan.leftover_temp_files = self.scanner.find_highest_counter(
            scan_root,
            name_regex if pattern.has_counter else None
        )
        counter = max(plan.highest_existing + 1, self.counter_start)

        state = _PlanState()
        for filename in sorted_files:
            source_path = os.path.join(source_folder, filename)
            try:
                item, counter = self._plan_one(filename, source_path, plan, name_regex, counter, state)
            except Exception as e:
                # One unreadable file must never stop the rest of the batch
                item = PlanItem(filename, source_path, PlanStatus.ERROR, note=str(e))
            plan.items.append(item)

        self._check_space(plan)
        return plan

    def _plan_one(
        self,
        filename: str,
        source_path: str,
        plan: RenamePlan,
        name_regex: Pattern[str],
        counter: int,
        state: "_PlanState"
    ) -> Tuple[PlanItem, int]:
        """
        Decide the fate of one source file

        Returns:
            Tuple of (plan item, counter to use for the next file)
        """
        pattern = self.rename_pattern
        base_name, extension = plan.base_name, plan.extension
        listings, planned = state.listings, state.planned

        note = ""
        if pattern.uses_file_date or self.folder_structure != FolderStructure.FLAT:
            _date, readable = read_file_datetime(source_path)
            if not readable:
                note = "its date could not be read, so today's date is used"

        subfolder = self._subfolder_for(source_path, base_name)
        dest_dir = os.path.join(plan.dest_folder, subfolder) if subfolder else plan.dest_folder
        if dest_dir not in state.in_place:
            state.in_place[dest_dir] = self._same_folder(dest_dir, plan.source_folder)
        in_place = state.in_place[dest_dir]

        try:
            size = os.path.getsize(source_path)
        except OSError:
            size = 0

        def make(status: PlanStatus, new_name: str, why: str = "") -> PlanItem:
            return PlanItem(
                source_name=filename,
                source_path=source_path,
                status=status,
                dest_dir=dest_dir,
                new_name=new_name,
                subfolder=subfolder,
                note=why or note,
                size=size
            )

        # Already named by this pattern and already where it belongs
        if in_place and name_regex.match(filename):
            return make(PlanStatus.KEEP, filename), counter

        new_name = pattern.generate_filename(base_name, extension, counter, source_path)

        # Last line of defence: no folder separators, no colon, nothing Windows refuses
        reason = invalid_filename_reason(new_name)
        if reason:
            return make(PlanStatus.INVALID, new_name, reason), counter

        on_disk = self._names_in(dest_dir, listings)
        given_out = planned.setdefault(os.path.normcase(os.path.abspath(dest_dir)), {})
        key = new_name.lower()

        if in_place and key == filename.lower():
            return make(PlanStatus.KEEP, filename), counter

        if pattern.has_counter:
            # Never reuse a taken name: move on to the next free number instead
            while key in on_disk or key in given_out:
                counter += 1
                new_name = pattern.generate_filename(base_name, extension, counter, source_path)
                if new_name.lower() == key:  # the counter is not changing the name
                    return make(PlanStatus.TAKEN, new_name), counter
                key = new_name.lower()
            item = make(PlanStatus.MOVE, new_name)
            given_out[key] = item
            return item, counter + 1

        # No counter in the pattern: the name-clash choice decides what happens
        # when the name is already in use
        if key in given_out or key in on_disk:
            if self.name_clash == NAME_CLASH_NUMBER:
                wanted = new_name
                stem = new_name[:-len(extension)] if new_name.lower().endswith(extension.lower()) else new_name
                suffix = 2
                while key in on_disk or key in given_out:
                    new_name = f"{stem}_{suffix}{extension}"
                    key = new_name.lower()
                    suffix += 1
                why = f"{wanted} was already in use, so _{suffix - 1} was added"
                item = make(PlanStatus.MOVE, new_name, f"{note}; {why}" if note else why)
                given_out[key] = item
                return item, counter

            why = IN_RUN if key in given_out else IN_DEST
            if self.name_clash == NAME_CLASH_STOP:
                if key in given_out:
                    first = given_out[key]
                    if first.status is PlanStatus.MOVE:
                        first.status = PlanStatus.CLASH
                        first.note = IN_RUN
                return make(PlanStatus.CLASH, new_name, why), counter
            return make(PlanStatus.TAKEN, new_name, why), counter

        item = make(PlanStatus.MOVE, new_name)
        given_out[key] = item
        return item, counter

    # ── moving ───────────────────────────────────────────────────────────────

    @staticmethod
    def _discard(path: str) -> None:
        """Remove a temp file if it exists (read-only or not)."""
        if not path:
            return
        try:
            os.remove(path)
        except PermissionError:
            try:
                os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
                os.remove(path)
            except OSError:
                pass
        except OSError:
            pass

    @staticmethod
    def _remove_original(source_path: str) -> None:
        """Delete the original after its copy is safely in place."""
        try:
            os.remove(source_path)
        except PermissionError:
            # A read-only original: clear the flag and try once more
            os.chmod(source_path, stat.S_IWRITE | stat.S_IREAD)
            os.remove(source_path)

    @staticmethod
    def _try_rename(source_path: str, dest_path: str) -> bool:
        """
        Move a file by renaming it, which only works within one drive

        Nothing is copied, so nothing can be left half-written, the file keeps
        its "date created", and Windows refuses to replace an existing file.

        Returns:
            True when the file was renamed, False when source and destination
            are on different drives (the caller then has to copy)

        Raises:
            OSError: For any other failure (name taken, file in use, ...)
        """
        try:
            os.rename(source_path, dest_path)
            return True
        except OSError as e:
            if e.errno == errno.EXDEV or getattr(e, 'winerror', None) == 17:
                return False
            raise

    def _copy_then_delete(self, source_path: str, dest_path: str) -> None:
        """
        Move a file to another drive: copy, check, name it, then delete the original

        The copy is written under a temporary name and only renamed to
        ``dest_path`` once it is complete and checked, so an interrupted or
        failed copy can never be mistaken for a finished file.

        Raises:
            IOError: If the copy does not match the original
            OSError: If file operations fail
        """
        temp_path = os.path.join(
            os.path.dirname(dest_path),
            f"{TEMP_PREFIX}{uuid.uuid4().hex[:12]}{TEMP_SUFFIX}"
        )
        try:
            source_size = os.path.getsize(source_path)
            shutil.copy2(source_path, temp_path)

            # A copy is a new file, stamped "created now". Give it the original's
            # date back; if the drive will not take it, say so once per run.
            if not copy_creation_date(source_path, temp_path) and os.name == 'nt' and not self._created_warned:
                self._created_warned = True
                self._log_status("Note: the destination would not keep each file's \"date created\"; it shows the time of the copy.")

            copied_size = os.path.getsize(temp_path)
            if copied_size != source_size:
                raise IOError(
                    f"Copy verification failed: size mismatch "
                    f"(source: {source_size}, copy: {copied_size})"
                )

            if self.verify_hash:
                if self._calculate_file_hash(source_path) != self._calculate_file_hash(temp_path):
                    raise IOError("Copy verification failed: hash mismatch")

            os.rename(temp_path, dest_path)  # refuses to replace an existing file
        except BaseException:
            self._discard(temp_path)
            raise

        # A complete, checked copy is in place: now the original can go
        try:
            self._remove_original(source_path)
        except OSError as e:
            # Undo, so the file is in one place only and can simply be tried again
            self._discard(dest_path)
            if os.path.lexists(dest_path):
                raise OSError(
                    f"the original could not be removed ({e}); the file is now in both folders"
                ) from e
            raise OSError(
                f"the original could not be removed ({e}); it was left where it was"
            ) from e

    def _move_file(self, source_path: str, dest_path: str) -> None:
        """Move one file to its new path without ever replacing an existing file."""
        if os.path.lexists(dest_path):
            raise FileExistsError(f"Destination already exists: {os.path.basename(dest_path)}")
        if not self._try_rename(source_path, dest_path):
            self._copy_then_delete(source_path, dest_path)

    @staticmethod
    def _ensure_dir(folder: str) -> List[str]:
        """Create ``folder`` (and its parents); return the folders that were made, outermost first."""
        made: List[str] = []
        current = os.path.abspath(folder)
        while not os.path.exists(current):
            made.append(current)
            parent = os.path.dirname(current)
            if parent == current:
                break
            current = parent
        os.makedirs(folder, exist_ok=True)
        made.reverse()
        return made

    def _move_one(self, item: PlanItem) -> FileOperationResult:
        """Carry out one planned move and report how it went."""
        dest_path = os.path.join(item.dest_dir, item.new_name)
        try:
            made = self._ensure_dir(item.dest_dir)
            if self.undo_log is not None:
                self.undo_log.add_dirs(made)
            self._move_file(item.source_path, dest_path)
            if self.undo_log is not None:
                self.undo_log.add(item.source_path, dest_path)

            if item.subfolder:
                self._log_status(f"Moved: {item.source_name} → {item.shown_path}")
            elif self._same_folder(os.path.dirname(item.source_path), item.dest_dir):
                self._log_status(f"Renamed: {item.source_name} → {item.new_name}")
            else:
                self._log_status(f"Moved: {item.source_name} → {item.new_name}")

            return FileOperationResult(
                success=True,
                source_file=item.source_name,
                destination_file=item.new_name
            )
        except Exception as e:
            self._log_status(f"Error processing {item.source_name}: {e}")
            return FileOperationResult(
                success=False,
                source_file=item.source_name,
                error_message=str(e)
            )

    def _log_plan(self, plan: RenamePlan) -> None:
        """Tell the user what was found before anything moves."""
        self._log_status(f"Found {len(plan.items)} files to process")
        self._log_status(f"Sorted by {self.sort_by.value} ({self.sort_order.value})")

        if self.base_name_folder:
            self._log_status(f"Files will be placed under folder: {plan.base_name}{os.sep}")

        if plan.highest_existing > 0:
            self._log_status(
                f"Highest number already used by this pattern in the destination: "
                f"{plan.highest_existing}. Continuing at {plan.highest_existing + 1}"
            )

        if plan.kept:
            self._log_status(
                f"{len(plan.kept)} file(s) already fit the pattern and are left alone"
            )

        if plan.leftover_temp_files:
            self._log_status(
                f"Note: {len(plan.leftover_temp_files)} unfinished copy file(s) from an interrupted "
                f"run are in the destination (names start with {TEMP_PREFIX} and end with "
                f"{TEMP_SUFFIX}). They are safe to delete. First: {plan.leftover_temp_files[0]}"
            )

        for item in plan.moves:
            if item.note:
                self._log_status(f"Note: {item.source_name}: {item.note}")

        for item in plan.taken:
            if item.note == IN_RUN:
                self._log_status(
                    f"Skipped: {item.source_name} (another file in this run also gets the name {item.shown_path})"
                )
            else:
                self._log_status(
                    f"Skipped: {item.source_name} (the name {item.shown_path} already exists in the destination)"
                )

        for item in plan.errors:
            self._log_status(f"Skipped: {item.source_name} ({item.note})")

        if plan.space_line:
            self._log_status(plan.space_line)

    def move_and_rename(
        self,
        source_folder: str,
        dest_folder: str,
        extension: str,
        base_name: str
    ) -> RunOutcome:
        """
        Move and rename files from source to destination

        The whole batch is planned first (see ``build_plan``) and then carried
        out exactly as planned (see ``run_plan``). This method does not raise:
        whatever happens is described in the returned outcome so the user can
        always be told.

        Args:
            source_folder: Source folder path
            dest_folder: Destination folder path
            extension: File extension to process
            base_name: Base name for renaming files

        Returns:
            RunOutcome with the plan, the result of every move, and the reason
            if nothing was moved or the run ended early
        """
        try:
            self._log_status(f"Scanning source folder for {extension} files...")
            plan = self.build_plan(source_folder, dest_folder, extension, base_name)
        except ValueError as e:
            # An input the form should have refused: nothing has been touched
            self._log_status(f"Nothing was moved. {e}")
            return RunOutcome(blocked=str(e))
        except Exception as e:
            self._log_status(f"Error: {e}")
            return RunOutcome(stopped=str(e))
        return self.run_plan(plan)

    def run_plan(self, plan: RenamePlan) -> RunOutcome:
        """
        Carry out a plan exactly as it stands

        This is what the Run button on the Preview does: the rows the user
        looked at are the moves made, with nothing worked out afresh. A file
        that has changed since the plan was made simply fails on its own (a
        file is never replaced) and the rest carry on.

        Returns:
            RunOutcome with the plan, the result of every move, and the reason
            if nothing was moved or the run ended early
        """
        outcome = RunOutcome(plan=plan)
        try:
            if not plan.items:
                self._log_status(f"No files found with extension '{plan.extension}' in source folder")
                return outcome

            self._log_plan(plan)

            outcome.blocked = plan.blocking_reason
            if outcome.blocked:
                self._log_status(f"Nothing was moved. {outcome.blocked}")
                return outcome

            moves = plan.moves
            if self.undo_log is not None and moves:
                self.undo_log.start(plan.source_folder, plan.dest_folder)
            for index, item in enumerate(moves, 1):
                if self.cancel_check and self.cancel_check():
                    outcome.cancelled = True
                    self._log_status("Operation cancelled by user")
                    break

                self._report_progress(index, len(moves), item.source_name)
                outcome.results.append(self._move_one(item))

        except Exception as e:
            outcome.stopped = str(e)
            self._log_status(f"Error: {e}")

        self._log_status(
            f"Operation completed: {outcome.moved} files moved, "
            f"{outcome.kept} already named, {outcome.failed} errors"
        )
        return outcome

    # ── undo ─────────────────────────────────────────────────────────────────

    def undo(self, log: UndoLog) -> UndoOutcome:
        """
        Put the files of the last run back where they came from

        The moves are undone last-first, each with the same never-replace move
        as the run itself, so a file that has since appeared under the old
        name is left alone and reported. Folders the run created are removed
        if undo leaves them empty. The log keeps whatever could not be put
        back, so undo can be tried again.

        Returns:
            UndoOutcome with one result per move and what is still outstanding
        """
        outcome = UndoOutcome()
        moves = log.moves
        created_dirs = log.created_dirs
        remaining: List[Tuple[str, str]] = []
        self._log_status(f"Undoing the run of {log.when}: putting {len(moves)} file(s) back...")

        for index, (source_path, dest_path) in enumerate(reversed(moves), 1):
            if self.cancel_check and self.cancel_check():
                outcome.cancelled = True
                self._log_status("Undo cancelled by user")
                remaining.extend(moves[:len(moves) - index + 1])   # the ones not reached
                break

            self._report_progress(index, len(moves), os.path.basename(dest_path))
            name = os.path.basename(dest_path)
            try:
                if not os.path.lexists(dest_path):
                    raise FileNotFoundError("it is no longer there")
                self._ensure_dir(os.path.dirname(source_path))
                self._move_file(dest_path, source_path)
                self._log_status(f"Put back: {name} → {os.path.basename(source_path)}")
                outcome.results.append(FileOperationResult(True, name, source_path))
            except Exception as e:
                self._log_status(f"Not put back: {name}: {e}")
                outcome.results.append(FileOperationResult(False, name, error_message=str(e)))
                remaining.append((source_path, dest_path))

        remaining.sort(key=lambda pair: moves.index(pair))
        outcome.remaining = remaining

        if not remaining:
            # Deepest folders first, so a tree the run made comes away whole
            for folder in sorted(created_dirs, key=len, reverse=True):
                try:
                    os.rmdir(folder)      # refuses a folder with anything in it
                    outcome.removed_dirs.append(folder)
                except OSError:
                    pass
        log.keep_only(remaining)

        self._log_status(
            f"Undo completed: {outcome.put_back} file(s) put back, {outcome.failed} not put back"
        )
        return outcome

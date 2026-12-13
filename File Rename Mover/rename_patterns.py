"""Rename pattern strategies for File Rename Mover application"""

from datetime import datetime
from typing import List, Optional, Pattern, Tuple
from enum import Enum
import html
import os
import re

from comfy_metadata import MetadataMissing, read_model_and_seed
from file_dates import read_file_datetime
from filename_rules import INVALID_FILENAME_CHARS, invalid_filename_reason
from name_cleanup import NameCleanup

# Smallest and largest number of digits {counter:N} may ask for
MIN_PADDING, MAX_PADDING = 1, 12

# What the Example line shows for the items read from a file's ComfyUI metadata
EXAMPLE_MODEL, EXAMPLE_SEED = "flux2_dev", 123456789


class PatternType(Enum):
    """Rename pattern types"""
    NUMBERING = "numbering"
    DATETIME = "datetime"
    PREFIX = "prefix"
    CUSTOM = "custom"


class DateTimeFormat(Enum):
    """DateTime format options"""
    YYYYMMDD = "%Y%m%d"
    YYYY_MM_DD = "%Y-%m-%d"
    YYYYMMDD_HHMMSS = "%Y%m%d_%H%M%S"
    YYYY_MM_DD_HH_MM_SS = "%Y-%m-%d_%H-%M-%S"
    MMDDYYYY = "%m%d%Y"
    DDMMYYYY = "%d%m%Y"

    @property
    def label(self) -> str:
        """
        The text the drop-down shows. It is the name as it comes out: the
        formats that write dashes are shown with dashes (``YYYY-MM-DD``).
        """
        return self.name.replace('YYYY_MM_DD_HH_MM_SS', 'YYYY-MM-DD_HH-MM-SS').replace('YYYY_MM_DD', 'YYYY-MM-DD')

    @classmethod
    def from_label(cls, text: str) -> 'DateTimeFormat':
        """
        Find a format from its label. The names older versions saved in the
        settings and in templates (``YYYY_MM_DD``) are understood too.

        Raises:
            KeyError: If the text is neither a label nor a name
        """
        text = (text or '').strip()
        for fmt in cls:
            if text in (fmt.label, fmt.name):
                return fmt
        raise KeyError(text)


def datetime_label(text: str) -> str:
    """The drop-down label for a saved format name (old or new spelling); unknown text is returned as it is"""
    try:
        return DateTimeFormat.from_label(text).label
    except KeyError:
        return text


def _counter_regex(padding: int, first: bool = True) -> str:
    """
    Regex for the counter as it is written in a name: exactly ``padding`` digits.

    Exactly, not "at least": ``Base_20260115.png`` carries a date, it is not file
    number 20,260,115. The first counter in a name is captured as group ``n``;
    any further one must repeat the same digits.
    """
    return rf"(?P<n>\d{{{padding}}})" if first else r"(?P=n)"


def _name_regex(body: str, extension: str) -> Pattern[str]:
    """Anchor ``body`` + extension into a case-insensitive whole-name regex."""
    return re.compile(rf"^{body}{re.escape(extension)}$", re.IGNORECASE)


_STRFTIME_REGEX = {
    '%Y': r'\d{4}', '%m': r'\d{2}', '%d': r'\d{2}',
    '%H': r'\d{2}', '%M': r'\d{2}', '%S': r'\d{2}',
}


def _strftime_regex(fmt: str) -> str:
    """Regex matching any date written with the strftime format ``fmt``."""
    out = []
    i = 0
    while i < len(fmt):
        code = fmt[i:i + 2]
        if code in _STRFTIME_REGEX:
            out.append(_STRFTIME_REGEX[code])
            i += 2
        else:
            out.append(re.escape(fmt[i]))
            i += 1
    return ''.join(out)


class RenamePattern:
    """Base class for rename patterns"""

    # How a file's own name is cleaned up before it is used ({original}, Prefix)
    cleanup: NameCleanup = NameCleanup()

    @property
    def uses_metadata(self) -> bool:
        """True when the names need the ComfyUI metadata inside each file."""
        return False

    def _original_name(self, file_path: Optional[str], fallback: str) -> str:
        """The file's own name without its extension, after the clean-up steps."""
        if not file_path:
            return fallback
        return self.cleanup.apply(os.path.splitext(os.path.basename(file_path))[0])

    @property
    def has_counter(self) -> bool:
        """True when the counter is part of every name this pattern makes."""
        return True

    @property
    def uses_file_date(self) -> bool:
        """True when the names depend on each file's own date."""
        return False

    @property
    def uses_base_name(self) -> bool:
        """True when the names are built from the Base Name field."""
        return True

    def generate_filename(
        self,
        base_name: str,
        extension: str,
        counter: int,
        file_path: Optional[str] = None
    ) -> str:
        """
        Generate a filename based on the pattern

        Args:
            base_name: Base name for the file
            extension: File extension
            counter: Counter for sequential numbering
            file_path: Optional path to original file (for datetime extraction)

        Returns:
            Generated filename
        """
        raise NotImplementedError

    def name_regex(self, base_name: str, extension: str) -> Pattern[str]:
        """
        Regular expression matching every name this pattern can produce

        It is how the app recognises its own work: the highest number already
        used in a destination is read from the names that match (group ``n``),
        and a file that already matches is not renamed again when source and
        destination are the same folder.

        Args:
            base_name: Base name the names are built from
            extension: File extension (with leading dot)

        Returns:
            Compiled, case-insensitive regex for the whole file name
        """
        raise NotImplementedError


class NumberingPattern(RenamePattern):
    """Simple numbering pattern: basename_000001.ext"""

    def __init__(self, padding: int = 6):
        """
        Initialize numbering pattern

        Args:
            padding: Number of digits for counter (default 6)
        """
        self.padding = padding

    def generate_filename(
        self,
        base_name: str,
        extension: str,
        counter: int,
        file_path: Optional[str] = None
    ) -> str:
        """Generate filename with numbering"""
        counter_str = str(counter).zfill(self.padding)
        return f"{base_name}_{counter_str}{extension}"

    def name_regex(self, base_name: str, extension: str) -> Pattern[str]:
        """Match basename_000001.ext"""
        return _name_regex(f"{re.escape(base_name)}_{_counter_regex(self.padding)}", extension)


class DateTimePattern(RenamePattern):
    """DateTime pattern: basename_YYYYMMDD_000001.ext"""

    def __init__(
        self,
        datetime_format: DateTimeFormat = DateTimeFormat.YYYYMMDD,
        include_counter: bool = True,
        use_file_date: bool = True,
        padding: int = 6
    ):
        """
        Initialize datetime pattern

        Args:
            datetime_format: Format for datetime string
            include_counter: Whether to include counter in filename
            use_file_date: If True, use file's date; otherwise use current date
            padding: Number of digits for counter
        """
        self.datetime_format = datetime_format
        self.include_counter = include_counter
        self.use_file_date = use_file_date
        self.padding = padding

    @property
    def has_counter(self) -> bool:
        return self.include_counter

    @property
    def uses_file_date(self) -> bool:
        return self.use_file_date

    def generate_filename(
        self,
        base_name: str,
        extension: str,
        counter: int,
        file_path: Optional[str] = None
    ) -> str:
        """Generate filename with datetime"""
        # Get datetime (today's date when the file's own date cannot be read)
        if self.use_file_date:
            dt, _readable = read_file_datetime(file_path)
        else:
            dt = datetime.now()

        # Format datetime
        dt_str = dt.strftime(self.datetime_format.value)

        # Build filename
        if self.include_counter:
            counter_str = str(counter).zfill(self.padding)
            return f"{base_name}_{dt_str}_{counter_str}{extension}"
        else:
            return f"{base_name}_{dt_str}{extension}"

    def name_regex(self, base_name: str, extension: str) -> Pattern[str]:
        """Match basename_<date>[_000001].ext for any date in this format"""
        body = f"{re.escape(base_name)}_{_strftime_regex(self.datetime_format.value)}"
        if self.include_counter:
            body += f"_{_counter_regex(self.padding)}"
        return _name_regex(body, extension)


class PrefixPattern(RenamePattern):
    """Prefix pattern: prefix_originalname.ext (the file keeps its own name)"""

    def __init__(self, prefix: str):
        """
        Initialize prefix pattern

        Args:
            prefix: Prefix to add in front of each file's own name
        """
        self.prefix = prefix

    @property
    def has_counter(self) -> bool:
        return False

    def generate_filename(
        self,
        base_name: str,
        extension: str,
        counter: int,
        file_path: Optional[str] = None
    ) -> str:
        """Generate filename with prefix"""
        return f"{self.prefix}_{self._original_name(file_path, base_name)}{extension}"

    def name_regex(self, base_name: str, extension: str) -> Pattern[str]:
        """Match prefix_<anything>.ext (a file that already carries the prefix)"""
        return _name_regex(f"{re.escape(self.prefix)}_.+", extension)


class CustomPattern(RenamePattern):
    """Custom pattern built from items such as {year} and {alt_text"..."}"""

    # Items a pattern can use. Their names are not case sensitive: the name
    # inside the braces is lower-cased while the pattern is read, so {Year},
    # {YEAR} and {year} are the same item.
    ITEM_NAMES = (
        'counter', 'date', 'time', 'datetime', 'year', 'month', 'day',
        'original', 'base', 'model', 'seed',
    )

    # Items whose value comes from the file's own date
    DATE_ITEMS = frozenset(('date', 'time', 'datetime', 'year', 'month', 'day'))

    # Items read from the ComfyUI metadata inside the file
    METADATA_ITEMS = frozenset(('model', 'seed'))

    # {alt_text"Christmas"} -> the text between the quotes, kept exactly as typed.
    # Anything else in braces is looked up as an item name.
    TOKEN_RE = re.compile(r'\{\s*alt_text\s*"([^"]*)"\s*\}|\{([^{}]*)\}', re.IGNORECASE)

    # {counter:3} -> a three-digit counter
    COUNTER_RE = re.compile(r'^counter(?:\s*:\s*(\d+))?$')

    # Same set FileValidator rejects: these are illegal in Windows file names, and
    # / and \\ would also start a new folder level in the destination path.
    INVALID_FILENAME_CHARS = INVALID_FILENAME_CHARS

    # Shown under every Custom Pattern box
    HINT = (
        'Items: {counter}, {counter:3}, {date}, {time}, {datetime}, {year}, {month}, {day}, '
        '{original}, {base}, {model}, {seed}, {alt_text"your text"}.  Comma = underscore.  '
        'A counter is always added.'
    )

    # Tooltip of every Custom Pattern box (rich text: a table keeps the two columns lined up)
    _HELP_ITEMS = (
        ('{counter}', '000001, 000002, ...'),
        ('{counter:3}', '001, 002, ...  (any number of digits from 1 to 12)'),
        ('{date}', '20261213'),
        ('{time}', '143005'),
        ('{datetime}', '20261213_143005'),
        ('{year}  {month}  {day}', '2026  12  13'),
        ('{original}', 'the name the file has now'),
        ('{base}', 'the Base Name box'),
        ('{model}', 'the model the image was made with (ComfyUI metadata)'),
        ('{seed}', 'the seed it was made with (ComfyUI metadata)'),
        ('{alt_text"your text"}', 'your own text, exactly as typed'),
    )
    HELP = (
        '<p><nobr>Build the new name from items and your own text.</nobr></p>'
        '<table cellspacing="0" cellpadding="1" style="margin-top:6px;">'
        + ''.join(
            f'<tr><td><nobr>{html.escape(item)}</nobr></td><td>&nbsp;&nbsp;&nbsp;&nbsp;</td>'
            f'<td><nobr>{html.escape(meaning)}</nobr></td></tr>'
            for item, meaning in _HELP_ITEMS
        )
        + '</table>'
        '<p><nobr>Dates and times are the file\'s modified date.</nobr><br>'
        '<nobr>{model} and {seed} are read from the ComfyUI metadata saved inside the file;</nobr><br>'
        '<nobr>a file without it is left where it is and the reason is shown.</nobr><br>'
        '<nobr>A comma between items becomes an underscore.</nobr><br>'
        '<nobr>Capital letters in item names do not matter: {Year} is {year}.</nobr></p>'
        '<p><nobr>A counter is always added, so no two files can get the same name.</nobr><br>'
        '<nobr>It goes at the end of the name unless you place {counter} yourself.</nobr></p>'
    )

    # How each item looks inside a finished name (see name_regex)
    _ITEM_REGEX = {
        'date': r'\d{8}',
        'time': r'\d{6}',
        'datetime': r'\d{8}_\d{6}',
        'year': r'\d{4}',
        'month': r'\d{2}',
        'day': r'\d{2}',
        'original': r'.+?',
        'model': r'.+?',
        'seed': r'\d+',
    }

    def __init__(self, pattern_string: str, padding: int = 6):
        """
        Initialize custom pattern

        Args:
            pattern_string: Pattern string with placeholders
            padding: Number of digits for the counter when the pattern does
                not say ({counter:3} asks for three)

        Example patterns:
            - "{year}-{month}-{day}_{counter}" -> "2025-11-27_000001"
            - "{date}_{original}" -> "20251127_photo_000001"
            - "IMG_{counter:3}_{datetime}" -> "IMG_001_20251127_143022"
            - "{base}_{model}_{seed}" -> "Holiday_flux2_dev_fp8_1187889454_000001"
            - '{alt_text"Christmas"},{year},{month},{alt_text"MMH3"}'
                  -> "Christmas_2026_01_MMH3_000001"

        A comma between items is turned into an underscore (spaces around the
        comma are dropped). {alt_text"..."} inserts the quoted text exactly as
        typed; its text is never scanned for placeholders or commas.

        Item names are not case sensitive ({Year} = {year}).

        A Custom Pattern always carries the counter, so two files can never be
        given the same name: when the pattern does not place {counter} itself,
        the counter is added to the end of the name.
        """
        self.pattern_string = pattern_string
        self._tokens, typed_padding = self._parse(pattern_string)
        self.padding = typed_padding or padding
        self._metadata: dict = {}  # file path -> (model, seed), read once per file

    @classmethod
    def sanitize_alt_text(cls, text: str) -> str:
        """
        Make alt text safe to use inside a file name.

        Removes characters that are illegal in file names or that would add a
        directory level (/ \\ : * ? " < > |), control characters, and any
        leading or trailing dots and spaces (Windows silently drops trailing
        ones, and a leading ".." is what is left of a "..\\.." path attempt).
        """
        cleaned = ''.join(
            ch for ch in text
            if ch not in cls.INVALID_FILENAME_CHARS and ord(ch) >= 32
        )
        return cleaned.strip('. ')

    @classmethod
    def parse(cls, text: str, add_counter: bool = True) -> List[Tuple[str, str]]:
        """
        Split a pattern into its parts

        Args:
            text: Pattern as typed
            add_counter: Add the counter to the end when the pattern has none

        Returns:
            List of (kind, value) tuples, in order:
                ('text', 'IMG_')       literal text; commas are already underscores
                ('alt', 'Christmas')   alt text, already cleaned for a file name
                ('item', 'year')       an item, its name in lower case
                ('unknown', '{foo}')   something in braces that is not an item
        """
        return cls._parse(text, add_counter)[0]

    @classmethod
    def _parse(cls, text: str, add_counter: bool = True) -> Tuple[List[Tuple[str, str]], int]:
        """parse() plus the number of digits the first {counter:N} asked for (0 when none did)."""
        tokens: List[Tuple[str, str]] = []
        padding = 0
        text = (text or '').strip()
        pos = 0

        for match in cls.TOKEN_RE.finditer(text):
            if match.start() > pos:
                tokens.append(('text', cls._literal(text[pos:match.start()])))
            if match.group(1) is not None:
                tokens.append(('alt', cls.sanitize_alt_text(match.group(1))))
            else:
                name = match.group(2).strip().lower()
                counter = cls.COUNTER_RE.match(name)
                if counter and counter.group(1) is not None:
                    digits = int(counter.group(1))
                    if MIN_PADDING <= digits <= MAX_PADDING:
                        tokens.append(('item', 'counter'))
                        padding = padding or digits
                    else:
                        tokens.append(('unknown', match.group(0)))
                elif name in cls.ITEM_NAMES:
                    tokens.append(('item', name))
                else:
                    tokens.append(('unknown', match.group(0)))
            pos = match.end()

        if pos < len(text):
            tokens.append(('text', cls._literal(text[pos:])))

        if add_counter and ('item', 'counter') not in tokens:
            if tokens and not cls._ends_with_separator(tokens[-1]):
                tokens.append(('text', '_'))
            tokens.append(('item', 'counter'))

        return tokens, padding

    @staticmethod
    def _literal(text: str) -> str:
        """Literal text of a pattern: a comma (and the spaces round it) is an underscore."""
        return re.sub(r'\s*,\s*', '_', text)

    @staticmethod
    def _ends_with_separator(token: Tuple[str, str]) -> bool:
        """True when the counter can follow this part without an extra underscore."""
        kind, value = token
        return kind in ('text', 'alt') and value.endswith(('_', '-', '.', ' '))

    @classmethod
    def check(cls, text: str) -> List[str]:
        """
        Find what has to be fixed before a pattern can be used

        Nothing is changed or stripped here (only alt text is cleaned up); the
        user is told what is wrong instead.

        Args:
            text: Pattern as typed

        Returns:
            List of plain-language problems; empty when the pattern is fine
        """
        text = (text or '').strip()
        if not text:
            return ["The Custom Pattern box is empty."]

        problems: List[str] = []
        items = ' '.join(f'{{{name}}}' for name in cls.ITEM_NAMES)

        for kind, value in cls.parse(text, add_counter=False):
            if kind == 'unknown':
                shown = value if len(value) <= 28 else value[:25] + '...}'
                inner = value[1:-1].strip().lower().replace(' ', '_')
                if inner.startswith(('alt_text', 'alttext')):
                    problems.append(
                        f'{shown} is not written correctly. Alt text needs straight double '
                        f'quotes, with no quote marks inside the text: {{alt_text"your text"}}'
                    )
                elif inner.startswith('counter'):
                    problems.append(
                        f'{shown} is not written correctly. The counter is {{counter}} or '
                        f'{{counter:3}} for a set number of digits, from {MIN_PADDING} to {MAX_PADDING}.'
                    )
                else:
                    problems.append(
                        f'{shown} is not an item. Use {items} or {{alt_text"your text"}}.'
                    )
            elif kind == 'text':
                if '{' in value or '}' in value:
                    problems.append("There is a { or } that is not part of an item.")
                bad = sorted({ch for ch in value if ch in INVALID_FILENAME_CHARS})
                if bad:
                    removed = "it is removed" if len(bad) == 1 else "they are removed"
                    problems.append(
                        "A file name cannot contain " + "  ".join(bad)
                        + f"  (inside alt text {removed} for you)."
                    )
                if any(ord(ch) < 32 for ch in value):
                    problems.append("The pattern contains a character that cannot be typed in a file name.")
            elif kind == 'alt' and not value:
                problems.append(
                    "An alt text has nothing left once the characters a file name "
                    "cannot contain are removed."
                )

        if not problems:
            sample = cls(text).generate_filename("Base", ".ext", 1, None)
            reason = invalid_filename_reason(sample)
            if reason:
                problems.append(f"This pattern makes a name Windows cannot use, because {reason}.")

        # Keep the first mention of each problem, in order
        return list(dict.fromkeys(problems))

    @property
    def has_counter(self) -> bool:
        return ('item', 'counter') in self._tokens

    @property
    def uses_base_name(self) -> bool:
        return ('item', 'base') in self._tokens

    @property
    def uses_file_date(self) -> bool:
        return any(kind == 'item' and value in self.DATE_ITEMS for kind, value in self._tokens)

    @property
    def uses_metadata(self) -> bool:
        return any(kind == 'item' and value in self.METADATA_ITEMS for kind, value in self._tokens)

    def _model_and_seed(self, file_path: Optional[str]) -> Tuple[str, str]:
        """
        The {model} and {seed} values for a file

        With no file, or a made-up one (the Example line), example values are
        shown. A real file without ComfyUI metadata, or without the value the
        pattern asks for, raises MetadataMissing with the reason in plain words.
        """
        if not file_path or not os.path.isfile(file_path):
            return EXAMPLE_MODEL, str(EXAMPLE_SEED)
        if file_path not in self._metadata:
            self._metadata[file_path] = read_model_and_seed(file_path)
        model, seed = self._metadata[file_path]
        wanted = {value for kind, value in self._tokens if kind == 'item' and value in self.METADATA_ITEMS}
        if 'model' in wanted and not model:
            raise MetadataMissing("its ComfyUI metadata names no model, so {model} cannot be filled in")
        if 'seed' in wanted and seed is None:
            raise MetadataMissing("its ComfyUI metadata has no seed, so {seed} cannot be filled in")
        return self.sanitize_alt_text(model or ''), str(seed if seed is not None else '')

    def generate_filename(
        self,
        base_name: str,
        extension: str,
        counter: int,
        file_path: Optional[str] = None
    ) -> str:
        """
        Generate filename with custom pattern

        Raises:
            MetadataMissing: When {model} or {seed} is used and the file has
                no ComfyUI metadata to read it from
        """
        # Get datetime (today's date when there is no file or its date cannot be read)
        dt, _readable = read_file_datetime(file_path)

        values = {
            'counter': str(counter).zfill(self.padding),
            'date': dt.strftime('%Y%m%d'),
            'time': dt.strftime('%H%M%S'),
            'datetime': dt.strftime('%Y%m%d_%H%M%S'),
            'year': dt.strftime('%Y'),
            'month': dt.strftime('%m'),
            'day': dt.strftime('%d'),
            'original': self._original_name(file_path, base_name),
            'base': base_name,
        }
        if self.uses_metadata:
            values['model'], values['seed'] = self._model_and_seed(file_path)

        # Each part is written once and never re-read, so text that comes from
        # a file name or from alt text is never mistaken for an item or a comma.
        parts = [values[value] if kind == 'item' else value for kind, value in self._tokens]

        return f"{''.join(parts)}{extension}"

    def name_regex(self, base_name: str, extension: str) -> Pattern[str]:
        """Match any name this pattern can produce, whatever the date, number or original name"""
        parts = []
        seen_counter = False
        for kind, value in self._tokens:
            if kind != 'item':
                parts.append(re.escape(value))
            elif value == 'counter':
                parts.append(_counter_regex(self.padding, first=not seen_counter))
                seen_counter = True
            elif value == 'base':
                parts.append(re.escape(base_name))
            else:
                parts.append(self._ITEM_REGEX[value])
        return _name_regex(''.join(parts), extension)


class PatternFactory:
    """Factory for creating rename patterns"""

    @staticmethod
    def create_pattern(
        pattern_type: PatternType,
        **kwargs
    ) -> RenamePattern:
        """
        Create a rename pattern

        Args:
            pattern_type: Type of pattern to create
            **kwargs: Additional arguments for pattern

        Returns:
            RenamePattern instance
        """
        if pattern_type == PatternType.NUMBERING:
            return NumberingPattern(
                padding=kwargs.get('padding', 6)
            )

        elif pattern_type == PatternType.DATETIME:
            return DateTimePattern(
                datetime_format=kwargs.get('datetime_format', DateTimeFormat.YYYYMMDD),
                include_counter=kwargs.get('include_counter', True),
                use_file_date=kwargs.get('use_file_date', True),
                padding=kwargs.get('padding', 6)
            )

        elif pattern_type == PatternType.PREFIX:
            return PrefixPattern(
                prefix=kwargs.get('prefix', 'file')
            )

        elif pattern_type == PatternType.CUSTOM:
            return CustomPattern(
                pattern_string=kwargs.get('pattern_string', '{counter}'),
                padding=kwargs.get('padding', 6)
            )

        else:
            raise ValueError(f"Unknown pattern type: {pattern_type}")

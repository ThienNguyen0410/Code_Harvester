"""code_lib.py

A standard-library-only toolkit for building Robotic Process Automation (RPA)
solutions: configuration, resilience helpers, file automation, data processing,
web automation, email automation, workflow orchestration, scheduling, storage,
credentials, metrics and reporting.

The module is intentionally dependency free so it can run inside any Python
3.9+ runtime. Several classes expose small extension points so production RPA
platforms (UiPath, Automation Anywhere, Power Automate, Robot Framework, ...)
can be integrated without changing the public API.

Example
-------
>>> from code_lib import AutomationSession, RPAConfig
>>> session = AutomationSession(RPAConfig.default())
>>> outcome = session.run_task("hello", lambda ctx: "world")
>>> outcome.value
'world'
"""

from __future__ import annotations

import abc
import base64
import collections
import contextlib
import csv
import dataclasses
import datetime as dt
import decimal
import fnmatch
import functools
import glob
import hashlib
import heapq
import hmac
import html
import html.parser
import http.client
import http.cookiejar
import imaplib
import inspect
import io
import itertools
import json
import logging
import logging.handlers
import math
import mimetypes
import os
import pathlib
import queue
import random
import re
import secrets
import shutil
import smtplib
import socket
import sqlite3
import statistics
import string
import tarfile
import tempfile
import textwrap
import threading
import time
import traceback
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ElementTree
import zipfile
from collections import OrderedDict, defaultdict, deque
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from email.message import EmailMessage
from enum import Enum
from pathlib import Path
from typing import (
    Any,
    Callable,
    Dict,
    Generic,
    Iterable,
    Iterator,
    List,
    Mapping,
    MutableMapping,
    Optional,
    Sequence,
    Set,
    Tuple,
    Type,
    TypeVar,
    Union,
)

__version__ = "1.0.0"

T = TypeVar("T")
R = TypeVar("R")
ActionCallable = Callable[["TaskContext"], Any]

__all__ = [
    "RPAError", "ConfigurationError", "ValidationError", "WorkflowError",
    "TaskExecutionError", "FileAutomationError", "WebAutomationError",
    "EmailAutomationError", "RPAConfig", "TaskStatus", "WorkflowStatus",
    "RetryPolicy", "CircuitBreaker", "Stopwatch", "FileManager",
    "DirectoryWatcher", "HTTPClient", "HTTPResponse", "EmailDraft",
    "EmailClient", "TaskContext", "Task", "Workflow", "WorkflowEngine",
    "WorkflowResult", "AutomationSession",
]


class RPAError(Exception):
    """Base class for every error raised by the toolkit."""


class ConfigurationError(RPAError):
    """Raised when the runtime configuration is invalid."""


class SelectorError(RPAError):
    """Raised when a UI or HTML selector cannot be parsed."""


class ElementNotFoundError(RPAError):
    """Raised when an element lookup returns no result."""


class TimeoutExceededError(RPAError):
    """Raised when a wait or timeout expires."""


class ValidationError(RPAError):
    """Raised when input data fails validation."""


class WorkflowError(RPAError):
    """Raised for invalid workflow definitions or transitions."""


class TaskExecutionError(RPAError):
    """Raised when a single automation task fails."""


class AuthenticationError(RPAError):
    """Raised when credentials are rejected by a remote system."""


class CircuitOpenError(RPAError):
    """Raised when a circuit breaker is open and rejects calls."""


class FileAutomationError(RPAError):
    """Raised when a file system operation fails."""


class DataProcessingError(RPAError):
    """Raised when structured data cannot be parsed or transformed."""


class WebAutomationError(RPAError):
    """Raised when an HTTP or scraping operation fails."""


class EmailAutomationError(RPAError):
    """Raised when an email cannot be composed or delivered."""


class CredentialError(RPAError):
    """Raised when secrets cannot be stored, read or rotated."""


class SchedulerError(RPAError):
    """Raised when a scheduled job is malformed or missed."""


class TemplateError(RPAError):
    """Raised when text templating fails."""


class QueueEmptyError(RPAError):
    """Raised when a work item is requested from an empty queue."""


class LogLevel(str, Enum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


class TaskStatus(str, Enum):
    PENDING = "pending"
    READY = "ready"
    RUNNING = "running"
    RETRYING = "retrying"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


class WorkflowStatus(str, Enum):
    CREATED = "created"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class FileChangeType(str, Enum):
    CREATED = "created"
    MODIFIED = "modified"
    DELETED = "deleted"


class MatchMode(str, Enum):
    EXACT = "exact"
    CONTAINS = "contains"
    PREFIX = "prefix"
    SUFFIX = "suffix"
    REGEX = "regex"
    GLOB = "glob"
    FUZZY = "fuzzy"


class Severity(str, Enum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class JobState(str, Enum):
    SCHEDULED = "scheduled"
    RUNNING = "running"
    FINISHED = "finished"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class RPAConfig:
    """Runtime configuration shared by all automation components."""

    workspace: Path = field(default_factory=lambda: Path.cwd())
    artifact_dir: Path = field(default_factory=lambda: Path.cwd() / "artifacts")
    log_dir: Path = field(default_factory=lambda: Path.cwd() / "logs")
    log_level: str = "INFO"
    log_to_console: bool = True
    log_max_bytes: int = 5 * 1024 * 1024
    log_backup_count: int = 3
    default_timeout: float = 30.0
    default_retries: int = 3
    retry_delay: float = 1.0
    retry_backoff: float = 2.0
    retry_jitter: float = 0.2
    dry_run: bool = False
    headless: bool = True
    max_workers: int = 4
    screenshot_on_error: bool = True
    stop_on_task_error: bool = False
    timezone_name: str = "UTC"
    user_agent: str = f"PythonRPA/{__version__}"
    extra: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.workspace = Path(self.workspace).expanduser().resolve()
        self.artifact_dir = Path(self.artifact_dir).expanduser()
        self.log_dir = Path(self.log_dir).expanduser()
        if self.default_timeout <= 0:
            raise ConfigurationError("default_timeout must be positive")
        if self.default_retries < 0:
            raise ConfigurationError("default_retries cannot be negative")
        if self.max_workers < 1:
            raise ConfigurationError("max_workers must be at least 1")

    @classmethod
    def default(cls) -> "RPAConfig":
        """Return a configuration anchored on the current working directory."""
        return cls()

    def ensure_directories(self) -> "RPAConfig":
        """Create workspace, artifact and log directories if missing."""
        for directory in (self.workspace, self.artifact_dir, self.log_dir):
            directory.mkdir(parents=True, exist_ok=True)
        return self

    def artifact_path(self, name: str) -> Path:
        """Return an absolute path inside the artifact directory."""
        return safe_join(self.artifact_dir, name)

    def log_path(self, name: str = "rpa.log") -> Path:
        """Return an absolute path inside the log directory."""
        return safe_join(self.log_dir, name)

    def to_dict(self) -> Dict[str, Any]:
        data = dataclasses.asdict(self)
        for key in ("workspace", "artifact_dir", "log_dir"):
            data[key] = str(data[key])
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "RPAConfig":
        known = {f.name for f in dataclasses.fields(cls)}
        payload = {key: value for key, value in data.items() if key in known}
        return cls(**payload)

    @classmethod
    def load(cls, path: Union[str, Path]) -> "RPAConfig":
        """Load configuration from a JSON file."""
        source = Path(path)
        if not source.exists():
            raise ConfigurationError(f"configuration file not found: {source}")
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ConfigurationError(f"invalid configuration JSON: {exc}") from exc
        return cls.from_dict(payload)

    def save(self, path: Union[str, Path]) -> Path:
        """Persist the configuration as pretty printed JSON."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")
        return target


def safe_join(root: Union[str, Path], *parts: str) -> Path:
    """Join path fragments while blocking directory traversal escapes."""
    base = Path(root).expanduser().resolve()
    candidate = base.joinpath(*parts).resolve()
    if candidate != base and base not in candidate.parents:
        raise FileAutomationError(f"path escapes workspace: {candidate}")
    return candidate


class JsonLogFormatter(logging.Formatter):
    """Render log records as single-line JSON documents."""

    def format(self, record: logging.LogRecord) -> str:
        payload: Dict[str, Any] = {
            "timestamp": dt.datetime.fromtimestamp(
                record.created, tz=timezone.utc
            ).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "module": record.module,
            "line": record.lineno,
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        extra = getattr(record, "extra_fields", None)
        if isinstance(extra, Mapping):
            payload["extra"] = dict(extra)
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(
    config: Optional[RPAConfig] = None,
    logger_name: str = "rpa",
    json_logs: bool = False,
) -> logging.Logger:
    """Configure a rotating logger once and return it."""
    cfg = config or RPAConfig.default()
    cfg.ensure_directories()
    logger = logging.getLogger(logger_name)
    logger.setLevel(getattr(logging, cfg.log_level.upper(), logging.INFO))
    logger.propagate = False
    if getattr(logger, "_rpa_configured", False):
        return logger
    formatter: logging.Formatter
    if json_logs:
        formatter = JsonLogFormatter()
    else:
        formatter = logging.Formatter(
            "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
        )
    file_handler = logging.handlers.RotatingFileHandler(
        cfg.log_path(),
        maxBytes=cfg.log_max_bytes,
        backupCount=cfg.log_backup_count,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    if cfg.log_to_console:
        console = logging.StreamHandler()
        console.setFormatter(formatter)
        logger.addHandler(console)
    logger._rpa_configured = True
    return logger


def get_logger(name: str = "rpa") -> logging.Logger:
    """Return a namespaced child logger of the toolkit logger."""
    if name == "rpa" or name.startswith("rpa."):
        return logging.getLogger(name)
    return logging.getLogger(f"rpa.{name}")


def utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


def local_now() -> datetime:
    """Return the current local timestamp."""
    return datetime.now()


def now_iso() -> str:
    """Return the current UTC timestamp formatted as ISO-8601."""
    return utc_now().isoformat()


def today_string(fmt: str = "%Y-%m-%d") -> str:
    """Return today's date using the supplied format."""
    return datetime.now().strftime(fmt)


_DURATION_UNITS = {
    "ms": 0.001,
    "s": 1.0,
    "sec": 1.0,
    "secs": 1.0,
    "m": 60.0,
    "min": 60.0,
    "mins": 60.0,
    "h": 3600.0,
    "hr": 3600.0,
    "hrs": 3600.0,
    "d": 86400.0,
}

_SIZE_UNITS = {
    "b": 1,
    "kb": 1024,
    "mb": 1024**2,
    "gb": 1024**3,
    "tb": 1024**4,
}


def parse_duration(value: Union[str, int, float]) -> float:
    """Convert a human readable duration such as ``"2m30s"`` to seconds."""
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().lower().replace(" ", "")
    if not text:
        raise ValidationError("duration cannot be empty")
    if re.fullmatch(r"\d+(\.\d+)?", text):
        return float(text)
    total = 0.0
    pattern = re.compile(r"(\d+(?:\.\d+)?)(ms|secs|sec|s|mins|min|m|hrs|hr|h|d)")
    position = 0
    for match in pattern.finditer(text):
        if match.start() != position:
            raise ValidationError(f"invalid duration: {value!r}")
        total += float(match.group(1)) * _DURATION_UNITS[match.group(2)]
        position = match.end()
    if position != len(text):
        raise ValidationError(f"invalid duration: {value!r}")
    return total


def format_duration(seconds: float) -> str:
    """Format seconds as a compact human readable string."""
    if seconds < 0:
        raise ValidationError("duration cannot be negative")
    if seconds < 1:
        return f"{seconds * 1000:.0f}ms"
    minutes, secs = divmod(int(round(seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    days, hours = divmod(hours, 24)
    parts: List[str] = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    if secs and not days:
        parts.append(f"{secs}s")
    return "".join(parts) or "0s"


def parse_size(value: Union[str, int, float]) -> int:
    """Convert ``"10MB"`` or ``"1.5 gb"`` to a byte count."""
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).strip().lower().replace(" ", "")
    match = re.fullmatch(r"(\d+(?:\.\d+)?)([kmgt]?b)?", text)
    if not match:
        raise ValidationError(f"invalid size: {value!r}")
    number = float(match.group(1))
    unit = match.group(2) or "b"
    return int(number * _SIZE_UNITS[unit])


def human_size(num_bytes: int) -> str:
    """Format a byte count using binary units."""
    if num_bytes < 0:
        raise ValidationError("size cannot be negative")
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.1f}{unit}" if unit != "B" else f"{int(size)}B"
        size /= 1024
    return f"{size:.1f}TB"


def clamp(value: T, minimum: T, maximum: T) -> T:
    """Constrain a comparable value to the inclusive range."""
    return max(minimum, min(maximum, value))


def chunked(items: Iterable[T], size: int) -> Iterator[List[T]]:
    """Yield consecutive lists of at most ``size`` items."""
    if size <= 0:
        raise ValidationError("chunk size must be positive")
    buffer: List[T] = []
    for item in items:
        buffer.append(item)
        if len(buffer) >= size:
            yield buffer
            buffer = []
    if buffer:
        yield buffer


def unique_preserving_order(items: Iterable[T]) -> List[T]:
    """Remove duplicates while keeping the original order."""
    seen: Set[Any] = set()
    result: List[T] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def wait_until(
    predicate: Callable[[], Any],
    timeout: float = 10.0,
    interval: float = 0.25,
    message: str = "condition not met",
) -> Any:
    """Poll a predicate until it returns a truthy value or timeout expires."""
    deadline = time.monotonic() + max(0.0, timeout)
    last_error: Optional[BaseException] = None
    while True:
        try:
            result = predicate()
            if result:
                return result
        except Exception as exc:  # noqa: BLE001 - polling must be tolerant
            last_error = exc
        if time.monotonic() >= deadline:
            detail = f": {last_error}" if last_error else ""
            raise TimeoutExceededError(f"{message} within {timeout}s{detail}")
        time.sleep(max(0.01, interval))


def sleep_until(target: datetime) -> None:
    """Sleep until a timezone-aware or naive timestamp is reached."""
    now = datetime.now(tz=target.tzinfo) if target.tzinfo else datetime.now()
    remaining = (target - now).total_seconds()
    if remaining > 0:
        time.sleep(remaining)


@dataclass
class RetryPolicy:
    """Configurable retry policy for flaky automation steps."""

    attempts: int = 3
    delay: float = 1.0
    backoff: float = 2.0
    jitter: float = 0.0
    exceptions: Tuple[Type[BaseException], ...] = (Exception,)
    on_retry: Optional[Callable[[int, BaseException, float], None]] = None

    def __post_init__(self) -> None:
        if self.attempts < 1:
            raise ConfigurationError("attempts must be at least 1")
        if self.delay < 0 or self.backoff < 1:
            raise ConfigurationError("invalid retry delay or backoff")

    def delay_for(self, attempt: int) -> float:
        """Compute the sleep time before the given attempt number."""
        base = self.delay * (self.backoff ** max(0, attempt - 1))
        if self.jitter <= 0:
            return base
        spread = base * self.jitter
        return max(0.0, base + random.uniform(-spread, spread))

    def execute(self, func: Callable[..., R], *args: Any, **kwargs: Any) -> R:
        """Call ``func`` retrying on the configured exception types."""
        last_error: Optional[BaseException] = None
        for attempt in range(1, self.attempts + 1):
            try:
                return func(*args, **kwargs)
            except self.exceptions as exc:  # type: ignore[misc]
                last_error = exc
                if attempt >= self.attempts:
                    break
                pause = self.delay_for(attempt)
                if self.on_retry:
                    self.on_retry(attempt, exc, pause)
                time.sleep(pause)
        raise TaskExecutionError(
            f"operation failed after {self.attempts} attempts: {last_error}"
        ) from last_error

    def __call__(self, func: Callable[..., R]) -> Callable[..., R]:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> R:
            return self.execute(func, *args, **kwargs)

        return wrapper


def retry(
    attempts: int = 3,
    delay: float = 1.0,
    backoff: float = 2.0,
    jitter: float = 0.0,
    exceptions: Tuple[Type[BaseException], ...] = (Exception,),
) -> Callable[[Callable[..., R]], Callable[..., R]]:
    """Decorator shorthand for :class:`RetryPolicy`."""
    return RetryPolicy(attempts, delay, backoff, jitter, exceptions)


class Stopwatch:
    """Measure elapsed wall-clock time across one or more intervals."""

    def __init__(self) -> None:
        self._started_at: Optional[float] = None
        self._stopped_at: Optional[float] = None
        self._laps: List[float] = []

    def start(self) -> "Stopwatch":
        self._started_at = time.perf_counter()
        self._stopped_at = None
        self._laps.clear()
        return self

    def stop(self) -> float:
        if self._started_at is None:
            raise RPAError("stopwatch was not started")
        self._stopped_at = time.perf_counter()
        return self.elapsed

    def reset(self) -> None:
        self._started_at = None
        self._stopped_at = None
        self._laps.clear()

    @property
    def running(self) -> bool:
        return self._started_at is not None and self._stopped_at is None

    @property
    def elapsed(self) -> float:
        if self._started_at is None:
            return 0.0
        end = self._stopped_at or time.perf_counter()
        return end - self._started_at

    def lap(self, name: Optional[str] = None) -> float:
        value = self.elapsed
        self._laps.append(value)
        return value

    @property
    def laps(self) -> List[float]:
        return list(self._laps)

    def __enter__(self) -> "Stopwatch":
        return self.start()

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()


class CircuitBreaker:
    """Protect remote systems from repeated failing calls."""

    def __init__(
        self,
        failure_threshold: int = 5,
        recovery_timeout: float = 30.0,
        expected_exception: Type[BaseException] = Exception,
        half_open_max_calls: int = 1,
    ) -> None:
        if failure_threshold < 1:
            raise ConfigurationError("failure_threshold must be positive")
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.expected_exception = expected_exception
        self.half_open_max_calls = max(1, half_open_max_calls)
        self._failures = 0
        self._successes = 0
        self._state = CircuitState.CLOSED
        self._opened_at: Optional[float] = None
        self._half_open_calls = 0
        self._lock = threading.RLock()

    @property
    def state(self) -> CircuitState:
        with self._lock:
            if self._state is CircuitState.OPEN and self._opened_at is not None:
                if time.monotonic() - self._opened_at >= self.recovery_timeout:
                    self._state = CircuitState.HALF_OPEN
                    self._half_open_calls = 0
            return self._state

    def reset(self) -> None:
        with self._lock:
            self._failures = 0
            self._successes = 0
            self._state = CircuitState.CLOSED
            self._opened_at = None
            self._half_open_calls = 0

    def record_success(self) -> None:
        with self._lock:
            self._successes += 1
            if self._state is CircuitState.HALF_OPEN:
                self._state = CircuitState.CLOSED
                self._failures = 0
                self._opened_at = None

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._state is CircuitState.HALF_OPEN:
                self._state = CircuitState.OPEN
                self._opened_at = time.monotonic()
            elif self._failures >= self.failure_threshold:
                self._state = CircuitState.OPEN
                self._opened_at = time.monotonic()

    def call(self, func: Callable[..., R], *args: Any, **kwargs: Any) -> R:
        with self._lock:
            state = self.state
            if state is CircuitState.OPEN:
                raise CircuitOpenError("circuit breaker is open")
            if state is CircuitState.HALF_OPEN:
                if self._half_open_calls >= self.half_open_max_calls:
                    raise CircuitOpenError("circuit breaker half-open budget exhausted")
                self._half_open_calls += 1
        try:
            result = func(*args, **kwargs)
        except self.expected_exception:
            self.record_failure()
            raise
        self.record_success()
        return result

    def __call__(self, func: Callable[..., R]) -> Callable[..., R]:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> R:
            return self.call(func, *args, **kwargs)

        return wrapper


_EMAIL_RE = re.compile(
    r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$"
)
_VN_PHONE_RE = re.compile(r"^(?:\+84|0)(?:2\d{9}|3\d{8}|5\d{8}|7\d{8}|8\d{8}|9\d{8})$")
_URL_RE = re.compile(r"^https?://[^\s/$.?#].[^\s]*$", re.IGNORECASE)
_IPV4_RE = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}$")
_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-5][0-9a-fA-F]{3}-"
    r"[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}$"
)


def is_email(value: str) -> bool:
    """Return whether the string looks like a valid email address."""
    return bool(_EMAIL_RE.fullmatch(value.strip()))


def is_vn_phone(value: str) -> bool:
    """Return whether the string is a Vietnamese mobile or landline number."""
    normalized = re.sub(r"[\s.\-()]", "", value)
    return bool(_VN_PHONE_RE.fullmatch(normalized))


def is_url(value: str) -> bool:
    """Return whether the string looks like an HTTP or HTTPS URL."""
    if not _URL_RE.fullmatch(value.strip()):
        return False
    parsed = urllib.parse.urlparse(value.strip())
    return bool(parsed.netloc)


def is_ipv4(value: str) -> bool:
    """Return whether the string is a dotted-quad IPv4 address."""
    if not _IPV4_RE.fullmatch(value):
        return False
    return all(0 <= int(part) <= 255 for part in value.split("."))


def is_uuid(value: str) -> bool:
    """Return whether the string is a canonical UUID."""
    return bool(_UUID_RE.fullmatch(value))


def luhn_checksum(number: str) -> int:
    """Return the Luhn checksum digit for a numeric string."""
    digits = [int(char) for char in number if char.isdigit()]
    parity = len(digits) % 2
    total = 0
    for index, digit in enumerate(digits):
        if index % 2 == parity:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10


def is_credit_card(value: str) -> bool:
    """Validate a card number with the Luhn algorithm."""
    digits = re.sub(r"[\s-]", "", value)
    if not digits.isdigit() or not 12 <= len(digits) <= 19:
        return False
    return luhn_checksum(digits) == 0


def is_strong_password(value: str, min_length: int = 10) -> bool:
    """Check basic password strength requirements."""
    if len(value) < min_length:
        return False
    checks = [
        re.search(r"[a-z]", value),
        re.search(r"[A-Z]", value),
        re.search(r"\d", value),
        re.search(r"[^A-Za-z0-9]", value),
    ]
    return all(checks)


def validate_required(data: Mapping[str, Any], fields: Sequence[str]) -> None:
    """Raise when any required field is missing or blank."""
    missing = [
        name
        for name in fields
        if name not in data or data[name] is None or str(data[name]).strip() == ""
    ]
    if missing:
        raise ValidationError(f"missing required fields: {', '.join(missing)}")


def validate_range(
    value: Union[int, float],
    minimum: Optional[float] = None,
    maximum: Optional[float] = None,
    label: str = "value",
) -> Union[int, float]:
    """Ensure a numeric value stays inside an inclusive range."""
    if minimum is not None and value < minimum:
        raise ValidationError(f"{label} must be >= {minimum}")
    if maximum is not None and value > maximum:
        raise ValidationError(f"{label} must be <= {maximum}")
    return value


def coerce_bool(value: Any) -> bool:
    """Convert common textual and numeric representations to bool."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value).strip().lower()
    if text in {"true", "1", "yes", "y", "on", "co", "có"}:
        return True
    if text in {"false", "0", "no", "n", "off", "khong", "không"}:
        return False
    raise ValidationError(f"cannot interpret as boolean: {value!r}")


def coerce_int(value: Any, default: Optional[int] = None) -> int:
    """Convert a value to int, optionally falling back to a default."""
    try:
        return int(str(value).strip().replace(",", ""))
    except (TypeError, ValueError):
        if default is not None:
            return default
        raise ValidationError(f"cannot interpret as integer: {value!r}")


def coerce_float(value: Any, default: Optional[float] = None) -> float:
    """Convert a value to float, optionally falling back to a default."""
    try:
        return float(str(value).strip().replace(",", ""))
    except (TypeError, ValueError):
        if default is not None:
            return default
        raise ValidationError(f"cannot interpret as number: {value!r}")


def coerce_date(value: Any, fmt: str = "%Y-%m-%d") -> date:
    """Convert a value to a :class:`datetime.date`."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return datetime.strptime(str(value).strip(), fmt).date()
    except ValueError as exc:
        raise ValidationError(f"cannot parse date: {value!r}") from exc


def slugify(text: str, separator: str = "-", max_length: int = 80) -> str:
    """Create a URL and file safe slug from arbitrary text."""
    normalized = strip_accents(str(text)).lower()
    normalized = re.sub(r"[^a-z0-9]+", separator, normalized)
    normalized = re.sub(f"{re.escape(separator)}+", separator, normalized)
    normalized = normalized.strip(separator)
    return normalized[:max_length].strip(separator)


def strip_accents(text: str) -> str:
    """Remove accents from characters when a Unicode equivalent exists."""
    decomposed = unicodedata.normalize("NFD", text)
    without_marks = "".join(
        char for char in decomposed if unicodedata.category(char) != "Mn"
    )
    return without_marks.replace("đ", "d").replace("Đ", "D")


def normalize_whitespace(text: str) -> str:
    """Collapse all runs of whitespace into single spaces."""
    return re.sub(r"\s+", " ", str(text)).strip()


def truncate(text: str, length: int, suffix: str = "...") -> str:
    """Shorten text to a maximum length, appending a suffix when cut."""
    if length <= 0:
        return ""
    if len(text) <= length:
        return text
    if len(suffix) >= length:
        return suffix[:length]
    return text[: length - len(suffix)] + suffix


def random_token(length: int = 32) -> str:
    """Return a cryptographically strong URL-safe token."""
    if length < 1:
        raise ValidationError("token length must be positive")
    return secrets.token_urlsafe(max(1, length))[:length]


def mask_secret(secret: str, visible: int = 4) -> str:
    """Mask a secret while keeping a small prefix for identification."""
    if not secret:
        return ""
    if len(secret) <= visible:
        return "*" * len(secret)
    return secret[:visible] + "*" * (len(secret) - visible)


def snake_to_camel(name: str) -> str:
    """Convert ``snake_case`` identifiers to ``camelCase``."""
    parts = name.split("_")
    return parts[0] + "".join(part.capitalize() for part in parts[1:])


def camel_to_snake(name: str) -> str:
    """Convert ``camelCase`` or ``PascalCase`` identifiers to ``snake_case``."""
    intermediate = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", intermediate).lower()


def similarity(left: str, right: str) -> float:
    """Return a fuzzy similarity ratio between two strings in [0, 1]."""
    import difflib

    return difflib.SequenceMatcher(None, left, right).ratio()


def fuzzy_match(
    candidate: str,
    choices: Iterable[str],
    threshold: float = 0.8,
) -> Optional[str]:
    """Return the closest choice above the similarity threshold."""
    best: Optional[str] = None
    best_score = 0.0
    for choice in choices:
        score = similarity(candidate.lower(), choice.lower())
        if score >= threshold and score > best_score:
            best, best_score = choice, score
    return best


_DEFAULT_DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%d/%m/%Y",
    "%d/%m/%Y %H:%M:%S",
    "%d-%m-%Y",
    "%m/%d/%Y",
    "%d %b %Y",
    "%d %B %Y",
)


def parse_datetime(
    value: Union[str, date, datetime],
    formats: Optional[Sequence[str]] = None,
) -> datetime:
    """Parse a timestamp using a list of candidate formats."""
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, dt.time.min)
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        pass
    for fmt in formats or _DEFAULT_DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValidationError(f"cannot parse datetime: {value!r}")


def is_business_day(value: date) -> bool:
    """Return whether a date falls Monday through Friday."""
    return value.weekday() < 5


def add_business_days(start: date, days: int) -> date:
    """Add a number of working days, skipping weekends."""
    current = start
    direction = 1 if days >= 0 else -1
    remaining = abs(days)
    while remaining:
        current += timedelta(days=direction)
        if is_business_day(current):
            remaining -= 1
    return current


def business_days_between(start: date, end: date) -> int:
    """Count business days between two dates, inclusive of start."""
    if end < start:
        return -business_days_between(end, start)
    count = 0
    current = start
    while current < end:
        if is_business_day(current):
            count += 1
        current += timedelta(days=1)
    return count


def daterange(start: date, end: date, inclusive: bool = True) -> Iterator[date]:
    """Yield consecutive dates from start to end."""
    current = start
    stop = end + timedelta(days=1) if inclusive else end
    while current < stop:
        yield current
        current += timedelta(days=1)


def start_of_month(value: date) -> date:
    """Return the first day of the month for a date."""
    return value.replace(day=1)


def end_of_month(value: date) -> date:
    """Return the last day of the month for a date."""
    if value.month == 12:
        return value.replace(day=31)
    next_month = value.replace(month=value.month + 1, day=1)
    return next_month - timedelta(days=1)


class FileLock:
    """Cross-platform advisory lock based on atomic lock-file creation."""

    def __init__(self, path: Union[str, Path], stale_after: float = 3600.0) -> None:
        self.path = Path(path)
        self.stale_after = stale_after
        self._acquired = False

    def acquire(self, timeout: float = 10.0, interval: float = 0.1) -> bool:
        deadline = time.monotonic() + timeout
        self.path.parent.mkdir(parents=True, exist_ok=True)
        while True:
            try:
                descriptor = os.open(
                    str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY
                )
                with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                    handle.write(f"pid={os.getpid()}\ntime={now_iso()}\n")
                self._acquired = True
                return True
            except FileExistsError:
                if self._is_stale():
                    with contextlib.suppress(OSError):
                        self.path.unlink()
                    continue
                if time.monotonic() >= deadline:
                    return False
                time.sleep(interval)

    def _is_stale(self) -> bool:
        try:
            age = time.time() - self.path.stat().st_mtime
        except OSError:
            return False
        return age > self.stale_after

    def release(self) -> None:
        if self._acquired:
            with contextlib.suppress(OSError):
                self.path.unlink()
            self._acquired = False

    def __enter__(self) -> "FileLock":
        if not self.acquire():
            raise FileAutomationError(f"could not acquire lock: {self.path}")
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.release()


class FileManager:
    """High-level, safety oriented file system automation helper."""

    def __init__(
        self,
        root: Union[str, Path, None] = None,
        config: Optional[RPAConfig] = None,
        dry_run: Optional[bool] = None,
    ) -> None:
        self.config = config or RPAConfig.default()
        self.root = Path(root).expanduser().resolve() if root else self.config.workspace
        self.dry_run = self.config.dry_run if dry_run is None else dry_run
        self.logger = get_logger("files")

    def path(self, *parts: str) -> Path:
        """Resolve a path relative to the managed root."""
        return safe_join(self.root, *parts)

    def exists(self, *parts: str) -> bool:
        return self.path(*parts).exists()

    def is_file(self, *parts: str) -> bool:
        return self.path(*parts).is_file()

    def is_dir(self, *parts: str) -> bool:
        return self.path(*parts).is_dir()

    def mkdir(self, *parts: str) -> Path:
        target = self.path(*parts)
        if not self.dry_run:
            target.mkdir(parents=True, exist_ok=True)
        return target

    def list_files(
        self,
        pattern: str = "*",
        recursive: bool = False,
        include_dirs: bool = False,
    ) -> List[Path]:
        """List files matching a glob pattern relative to the root."""
        base = self.root
        matches = base.rglob(pattern) if recursive else base.glob(pattern)
        results = [
            item for item in matches if include_dirs or item.is_file()
        ]
        return sorted(results)

    def iter_files(
        self,
        pattern: str = "*",
        recursive: bool = True,
    ) -> Iterator[Path]:
        for item in self.list_files(pattern, recursive=recursive):
            yield item

    def read_text(self, *parts: str, encoding: str = "utf-8") -> str:
        target = self.path(*parts)
        try:
            return target.read_text(encoding=encoding)
        except OSError as exc:
            raise FileAutomationError(f"cannot read {target}: {exc}") from exc

    def write_text(
        self,
        content: str,
        *parts: str,
        encoding: str = "utf-8",
        atomic: bool = True,
    ) -> Path:
        target = self.path(*parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        if self.dry_run:
            return target
        if atomic:
            descriptor, temp_name = tempfile.mkstemp(
                dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp"
            )
            try:
                with os.fdopen(descriptor, "w", encoding=encoding, newline="") as handle:
                    handle.write(content)
                os.replace(temp_name, target)
            except BaseException:
                with contextlib.suppress(OSError):
                    os.unlink(temp_name)
                raise
        else:
            target.write_text(content, encoding=encoding)
        return target

    def append_text(self, content: str, *parts: str, encoding: str = "utf-8") -> Path:
        target = self.path(*parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        if not self.dry_run:
            with target.open("a", encoding=encoding) as handle:
                handle.write(content)
        return target

    def read_json(self, *parts: str) -> Any:
        try:
            return json.loads(self.read_text(*parts))
        except json.JSONDecodeError as exc:
            raise DataProcessingError(f"invalid JSON in {self.path(*parts)}") from exc

    def write_json(
        self,
        payload: Any,
        *parts: str,
        indent: int = 2,
        ensure_ascii: bool = False,
    ) -> Path:
        return self.write_text(
            json.dumps(payload, indent=indent, ensure_ascii=ensure_ascii, default=str),
            *parts,
        )

    def read_csv(
        self,
        *parts: str,
        encoding: str = "utf-8-sig",
        delimiter: str = ",",
    ) -> List[Dict[str, str]]:
        target = self.path(*parts)
        try:
            with target.open("r", encoding=encoding, newline="") as handle:
                return [dict(row) for row in csv.DictReader(handle, delimiter=delimiter)]
        except OSError as exc:
            raise DataProcessingError(f"cannot read CSV {target}: {exc}") from exc

    def write_csv(
        self,
        rows: Iterable[Mapping[str, Any]],
        *parts: str,
        encoding: str = "utf-8-sig",
        delimiter: str = ",",
        fieldnames: Optional[Sequence[str]] = None,
    ) -> Path:
        records = [dict(row) for row in rows]
        if fieldnames is None:
            fieldnames = list(records[0].keys()) if records else []
        target = self.path(*parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        if self.dry_run:
            return target
        with target.open("w", encoding=encoding, newline="") as handle:
            writer = csv.DictWriter(
                handle, fieldnames=list(fieldnames), delimiter=delimiter
            )
            writer.writeheader()
            writer.writerows(records)
        return target

    def read_jsonl(self, *parts: str) -> List[Any]:
        lines = self.read_text(*parts).splitlines()
        return [json.loads(line) for line in lines if line.strip()]

    def append_jsonl(self, payload: Any, *parts: str) -> Path:
        return self.append_text(json.dumps(payload, ensure_ascii=False, default=str) + "\n", *parts)

    def copy(
        self,
        source: Union[str, Path],
        destination: Union[str, Path],
        overwrite: bool = False,
    ) -> Path:
        src = Path(source) if Path(source).is_absolute() else self.path(str(source))
        dst = Path(destination) if Path(destination).is_absolute() else self.path(str(destination))
        if dst.exists() and not overwrite:
            raise FileAutomationError(f"destination already exists: {dst}")
        if not self.dry_run:
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(src, dst, dirs_exist_ok=overwrite)
            else:
                shutil.copy2(src, dst)
        return dst

    def move(
        self,
        source: Union[str, Path],
        destination: Union[str, Path],
        overwrite: bool = False,
    ) -> Path:
        src = Path(source) if Path(source).is_absolute() else self.path(str(source))
        dst = Path(destination) if Path(destination).is_absolute() else self.path(str(destination))
        if dst.exists() and not overwrite:
            raise FileAutomationError(f"destination already exists: {dst}")
        if not self.dry_run:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
        return dst

    def rename(self, target: Union[str, Path], new_name: str) -> Path:
        source = Path(target) if Path(target).is_absolute() else self.path(str(target))
        destination = source.with_name(new_name)
        return self.move(source, destination, overwrite=False)

    def delete(self, *parts: str, missing_ok: bool = True) -> bool:
        target = self.path(*parts)
        if not target.exists():
            if missing_ok:
                return False
            raise FileAutomationError(f"path does not exist: {target}")
        if not self.dry_run:
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()
        return True

    def size(self, *parts: str) -> int:
        return self.path(*parts).stat().st_size

    def checksum(self, *parts: str, algorithm: str = "sha256") -> str:
        digest = hashlib.new(algorithm)
        with self.path(*parts).open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
        return digest.hexdigest()

@dataclass(frozen=True)
class FileChange:
    change_type: FileChangeType
    path: Path
    size: int = 0
    modified_at: float = 0.0

    def __str__(self) -> str:
        return f"{self.change_type.value}: {self.path}"


class DirectoryWatcher:
    """Detect file creations, modifications and deletions by polling."""

    def __init__(
        self,
        directory: Union[str, Path],
        pattern: str = "*",
        recursive: bool = False,
    ) -> None:
        self.directory = Path(directory)
        if not self.directory.is_dir():
            raise FileAutomationError(f"not a directory: {self.directory}")
        self.pattern = pattern
        self.recursive = recursive
        self._snapshot = self.scan()

    def scan(self) -> Dict[Path, Tuple[float, int]]:
        state: Dict[Path, Tuple[float, int]] = {}
        iterator = (
            self.directory.rglob(self.pattern)
            if self.recursive
            else self.directory.glob(self.pattern)
        )
        for item in iterator:
            if item.is_file():
                try:
                    stat = item.stat()
                except OSError:
                    continue
                state[item] = (stat.st_mtime, stat.st_size)
        return state

    def poll(self) -> List[FileChange]:
        """Compare the current directory state with the previous snapshot."""
        current = self.scan()
        changes: List[FileChange] = []
        for path, (mtime, size) in current.items():
            if path not in self._snapshot:
                changes.append(FileChange(FileChangeType.CREATED, path, size, mtime))
            elif self._snapshot[path] != (mtime, size):
                changes.append(FileChange(FileChangeType.MODIFIED, path, size, mtime))
        for path in self._snapshot:
            if path not in current:
                changes.append(FileChange(FileChangeType.DELETED, path))
        self._snapshot = current
        return changes

    def watch(
        self,
        callback: Callable[[FileChange], None],
        interval: float = 1.0,
        iterations: Optional[int] = None,
        stop_event: Optional[threading.Event] = None,
    ) -> int:
        """Poll for changes and invoke the callback for each event."""
        delivered = 0
        count = 0
        while True:
            if stop_event is not None and stop_event.is_set():
                break
            for change in self.poll():
                callback(change)
                delivered += 1
            count += 1
            if iterations is not None and count >= iterations:
                break
            time.sleep(max(0.05, interval))
        return delivered


class TempWorkspace:
    """Context manager that owns a temporary working directory."""

    def __init__(
        self,
        prefix: str = "rpa-",
        cleanup: bool = True,
        parent: Optional[Union[str, Path]] = None,
    ) -> None:
        self.prefix = prefix
        self.cleanup = cleanup
        self.parent = str(parent) if parent else None
        self.path: Path = Path()

    def __enter__(self) -> Path:
        self.path = Path(tempfile.mkdtemp(prefix=self.prefix, dir=self.parent))
        return self.path

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self.cleanup:
            shutil.rmtree(self.path, ignore_errors=True)


@dataclass
class HTTPResponse:
    """Lightweight container for the result of an HTTP request."""

    status: int
    headers: Dict[str, str]
    body: bytes
    url: str
    elapsed: float

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 400

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")

    def json(self) -> Any:
        try:
            return json.loads(self.text)
        except json.JSONDecodeError as exc:
            raise WebAutomationError(f"response is not valid JSON: {self.url}") from exc

    def raise_for_status(self) -> "HTTPResponse":
        if not self.ok:
            raise WebAutomationError(f"HTTP {self.status} for {self.url}")
        return self


class HTTPClient:
    """Cookie-aware HTTP client used by web scraping and API automations."""

    def __init__(
        self,
        base_url: str = "",
        headers: Optional[Mapping[str, str]] = None,
        timeout: float = 30.0,
        retries: int = 3,
        verify_ssl: bool = True,
        user_agent: Optional[str] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/") + "/" if base_url else ""
        self.timeout = timeout
        self.retries = retries
        self.headers: Dict[str, str] = {
            "User-Agent": user_agent or f"PythonRPA/{__version__}",
            "Accept": "*/*",
        }
        if headers:
            self.headers.update(headers)
        self._cookie_jar = http.cookiejar.CookieJar()
        handlers: List[Any] = [urllib.request.HTTPCookieProcessor(self._cookie_jar)]
        if not verify_ssl:
            import ssl

            context = ssl.create_default_context()
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
            handlers.append(urllib.request.HTTPSHandler(context=context))
        self._opener = urllib.request.build_opener(*handlers)

    def _url(self, url: str, params: Optional[Mapping[str, Any]] = None) -> str:
        if re.match(r"^https?://", url, re.IGNORECASE):
            target = url
        else:
            target = urllib.parse.urljoin(self.base_url, url)
        if params:
            separator = "&" if urllib.parse.urlparse(target).query else "?"
            target = f"{target}{separator}{urllib.parse.urlencode(params, doseq=True)}"
        return target

    def request(
        self,
        method: str,
        url: str,
        params: Optional[Mapping[str, Any]] = None,
        data: Any = None,
        json_body: Any = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> HTTPResponse:
        target = self._url(url, params)
        merged = dict(self.headers)
        if headers:
            merged.update(headers)
        payload: Optional[bytes] = None
        if json_body is not None:
            payload = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            merged.setdefault("Content-Type", "application/json")
        elif data is not None:
            if isinstance(data, Mapping):
                payload = urllib.parse.urlencode(data, doseq=True).encode("utf-8")
                merged.setdefault(
                    "Content-Type", "application/x-www-form-urlencoded"
                )
            elif isinstance(data, str):
                payload = data.encode("utf-8")
            else:
                payload = bytes(data)

        def send() -> HTTPResponse:
            request = urllib.request.Request(
                target, data=payload, method=method.upper(), headers=merged
            )
            watch = Stopwatch().start()
            try:
                with self._opener.open(
                    request, timeout=timeout if timeout is not None else self.timeout
                ) as response:
                    body = response.read()
                    return HTTPResponse(
                        response.status,
                        dict(response.headers),
                        body,
                        response.geturl(),
                        watch.stop(),
                    )
            except urllib.error.HTTPError as exc:
                body = exc.read()
                return HTTPResponse(
                    exc.code,
                    dict(exc.headers or {}),
                    body,
                    target,
                    watch.stop(),
                )
            except (urllib.error.URLError, socket.timeout, TimeoutError) as exc:
                raise WebAutomationError(f"request failed: {method} {target}: {exc}") from exc

        policy = RetryPolicy(
            attempts=max(1, self.retries + 1),
            delay=0.5,
            backoff=2.0,
            exceptions=(Exception,),
        )
        try:
            return policy.execute(send)
        except TaskExecutionError as exc:
            raise WebAutomationError(str(exc)) from exc

    def get(self, url: str, **kwargs: Any) -> HTTPResponse:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> HTTPResponse:
        return self.request("POST", url, **kwargs)

    def put(self, url: str, **kwargs: Any) -> HTTPResponse:
        return self.request("PUT", url, **kwargs)

    def delete(self, url: str, **kwargs: Any) -> HTTPResponse:
        return self.request("DELETE", url, **kwargs)

    def get_json(self, url: str, **kwargs: Any) -> Any:
        return self.get(url, **kwargs).raise_for_status().json()

    def post_json(self, url: str, payload: Any, **kwargs: Any) -> Any:
        return self.post(url, json_body=payload, **kwargs).raise_for_status().json()

    def set_basic_auth(self, username: str, password: str) -> None:
        token = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
        self.headers["Authorization"] = f"Basic {token}"

    def set_bearer_token(self, token: str) -> None:
        self.headers["Authorization"] = f"Bearer {token}"

    def download(self, url: str, destination: Union[str, Path], **kwargs: Any) -> Path:
        response = self.get(url, **kwargs).raise_for_status()
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(response.body)
        return target

    def cookies(self) -> List[Dict[str, str]]:
        return [
            {
                "name": cookie.name,
                "value": cookie.value,
                "domain": cookie.domain,
                "path": cookie.path,
            }
            for cookie in self._cookie_jar
        ]

    def close(self) -> None:
        self._cookie_jar.clear()


@dataclass
class EmailDraft:
    """Declarative description of an outgoing email."""

    sender: str
    to: List[str]
    subject: str
    body: str
    cc: List[str] = field(default_factory=list)
    bcc: List[str] = field(default_factory=list)
    html: bool = False
    attachments: List[Path] = field(default_factory=list)


class EmailClient:
    """SMTP based email automation client with attachment support."""

    def __init__(
        self,
        host: str,
        port: int = 587,
        username: Optional[str] = None,
        password: Optional[str] = None,
        use_tls: bool = True,
        use_ssl: bool = False,
        timeout: float = 30.0,
        dry_run: bool = False,
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.use_tls = use_tls
        self.use_ssl = use_ssl
        self.timeout = timeout
        self.dry_run = dry_run

    def build_message(self, draft: EmailDraft) -> EmailMessage:
        recipients = list(draft.to) + list(draft.cc) + list(draft.bcc)
        if not recipients:
            raise EmailAutomationError("email has no recipients")
        invalid = [address for address in recipients if not is_email(address)]
        if invalid:
            raise ValidationError(f"invalid email recipients: {', '.join(invalid)}")
        message = EmailMessage()
        message["From"] = draft.sender
        message["To"] = ", ".join(draft.to)
        message["Subject"] = draft.subject
        if draft.cc:
            message["Cc"] = ", ".join(draft.cc)
        if draft.html:
            plain = re.sub(r"<[^>]+>", " ", draft.body)
            message.set_content(normalize_whitespace(plain))
            message.add_alternative(draft.body, subtype="html")
        else:
            message.set_content(draft.body)
        for attachment in draft.attachments:
            source = Path(attachment)
            if not source.is_file():
                raise EmailAutomationError(f"attachment not found: {source}")
            mime, _ = mimetypes.guess_type(source.name)
            maintype, subtype = (mime or "application/octet-stream").split("/", 1)
            message.add_attachment(
                source.read_bytes(),
                maintype=maintype,
                subtype=subtype,
                filename=source.name,
            )
        return message

    def send(self, draft: EmailDraft) -> EmailMessage:
        message = self.build_message(draft)
        if self.dry_run:
            return message
        try:
            if self.use_ssl:
                with smtplib.SMTP_SSL(
                    self.host, self.port, timeout=self.timeout
                ) as smtp:
                    if self.username and self.password:
                        smtp.login(self.username, self.password)
                    smtp.send_message(message)
            else:
                with smtplib.SMTP(self.host, self.port, timeout=self.timeout) as smtp:
                    smtp.ehlo()
                    if self.use_tls:
                        smtp.starttls()
                        smtp.ehlo()
                    if self.username and self.password:
                        smtp.login(self.username, self.password)
                    smtp.send_message(message)
        except (smtplib.SMTPException, OSError) as exc:
            raise EmailAutomationError(f"cannot send email to {draft.to}: {exc}") from exc
        return message

    def send_many(self, drafts: Iterable[EmailDraft]) -> List[EmailMessage]:
        return [self.send(draft) for draft in drafts]


@dataclass
class TaskContext:
    """Execution context handed to every workflow task action."""

    workflow_name: str
    task_name: str
    config: RPAConfig
    logger: logging.Logger
    parameters: Dict[str, Any] = field(default_factory=dict)
    results: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Task:
    """A single unit of automation work inside a workflow."""

    name: str
    action: Callable[[TaskContext], Any]
    parameters: Dict[str, Any] = field(default_factory=dict)
    depends_on: Tuple[str, ...] = ()
    retries: int = 0
    timeout: float = 30.0
    status: TaskStatus = TaskStatus.PENDING
    attempts: int = 0
    result: Any = None
    error: Optional[str] = None
    duration: float = 0.0
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None

    def run(self, context: TaskContext) -> Any:
        if self.status is TaskStatus.SUCCEEDED:
            return self.result
        from concurrent.futures import ThreadPoolExecutor

        self.status = TaskStatus.RUNNING
        self.started_at = utc_now()
        self.attempts = 0
        self.error = None

        def on_retry(attempt: int, exc: BaseException, pause: float) -> None:
            self.status = TaskStatus.RETRYING
            context.logger.warning(
                "task %s failed on attempt %s, retrying in %.2fs: %s",
                self.name,
                attempt,
                pause,
                exc,
            )

        def invoke() -> Any:
            self.attempts += 1
            watch = Stopwatch().start()
            pool = ThreadPoolExecutor(max_workers=1)
            try:
                future = pool.submit(self.action, context)
                return future.result(timeout=self.timeout)
            except Exception as exc:
                if isinstance(exc, TimeoutExceededError):
                    raise
                raise exc
            finally:
                pool.shutdown(wait=False)
                self.duration = watch.stop()

        policy = RetryPolicy(
            attempts=max(1, self.retries + 1),
            delay=0.5,
            backoff=2.0,
            exceptions=(Exception,),
            on_retry=on_retry,
        )
        try:
            self.result = policy.execute(invoke)
        except Exception as exc:
            self.status = TaskStatus.FAILED
            self.error = str(exc)
            self.finished_at = utc_now()
            raise TaskExecutionError(f"task {self.name!r} failed: {exc}") from exc
        self.status = TaskStatus.SUCCEEDED
        self.finished_at = utc_now()
        return self.result


@dataclass
class Workflow:
    """Directed acyclic graph of automation tasks."""

    name: str
    description: str = ""
    tasks: Dict[str, Task] = field(default_factory=dict)
    status: WorkflowStatus = WorkflowStatus.CREATED

    def add_task(self, task: Task) -> "Workflow":
        if task.name in self.tasks:
            raise WorkflowError(f"duplicate task name: {task.name}")
        self.tasks[task.name] = task
        return self

    def get_task(self, name: str) -> Task:
        try:
            return self.tasks[name]
        except KeyError as exc:
            raise WorkflowError(f"unknown task: {name}") from exc

    def validate(self) -> "Workflow":
        for task in self.tasks.values():
            missing = [dep for dep in task.depends_on if dep not in self.tasks]
            if missing:
                raise WorkflowError(
                    f"task {task.name!r} depends on unknown tasks: {', '.join(missing)}"
                )
        self.topological_order()
        return self

    def topological_order(self) -> List[Task]:
        indegree = {name: 0 for name in self.tasks}
        children: Dict[str, List[str]] = defaultdict(list)
        for task in self.tasks.values():
            for dependency in task.depends_on:
                if dependency not in self.tasks:
                    raise WorkflowError(
                        f"task {task.name!r} depends on unknown task {dependency!r}"
                    )
                indegree[task.name] += 1
                children[dependency].append(task.name)
        ready = deque(sorted(name for name, count in indegree.items() if count == 0))
        ordered: List[Task] = []
        while ready:
            name = ready.popleft()
            ordered.append(self.tasks[name])
            for child in sorted(children[name]):
                indegree[child] -= 1
                if indegree[child] == 0:
                    ready.append(child)
        if len(ordered) != len(self.tasks):
            raise WorkflowError(f"workflow {self.name!r} contains a dependency cycle")
        return ordered

    def reset(self) -> "Workflow":
        for task in self.tasks.values():
            task.status = TaskStatus.PENDING
            task.result = None
            task.error = None
            task.attempts = 0
            task.duration = 0.0
        self.status = WorkflowStatus.CREATED
        return self

    def __len__(self) -> int:
        return len(self.tasks)


@dataclass
class WorkflowResult:
    """Outcome of a workflow run, including per-task details."""

    workflow: str
    status: WorkflowStatus
    tasks: Dict[str, Task]
    started_at: datetime
    finished_at: datetime
    duration: float

    @property
    def succeeded(self) -> bool:
        return self.status is WorkflowStatus.COMPLETED

    def failed_tasks(self) -> List[str]:
        return [
            name
            for name, task in self.tasks.items()
            if task.status is TaskStatus.FAILED
        ]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "workflow": self.workflow,
            "status": self.status.value,
            "duration": round(self.duration, 3),
            "tasks": {
                name: {
                    "status": task.status.value,
                    "attempts": task.attempts,
                    "duration": round(task.duration, 3),
                    "result": task.result,
                    "error": task.error,
                }
                for name, task in self.tasks.items()
            },
        }


class WorkflowEngine:
    """Sequential workflow executor that honors task dependencies."""

    def __init__(
        self,
        config: Optional[RPAConfig] = None,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        self.config = config or RPAConfig.default()
        self.logger = logger or get_logger("workflow")

    def run(
        self,
        workflow: Workflow,
        parameters: Optional[Mapping[str, Any]] = None,
        stop_on_error: Optional[bool] = None,
    ) -> WorkflowResult:
        workflow.validate()
        workflow.status = WorkflowStatus.RUNNING
        started_at = utc_now()
        watch = Stopwatch().start()
        results: Dict[str, Any] = {}
        failed = False
        stop = self.config.stop_on_task_error if stop_on_error is None else stop_on_error
        for task in workflow.topological_order():
            if failed and stop:
                task.status = TaskStatus.SKIPPED
                continue
            context = TaskContext(
                workflow_name=workflow.name,
                task_name=task.name,
                config=self.config,
                logger=self.logger,
                parameters=dict(parameters or {}),
                results=results,
            )
            try:
                results[task.name] = task.run(context)
                self.logger.info("task %s succeeded in %.2fs", task.name, task.duration)
            except TaskExecutionError as exc:
                failed = True
                results[task.name] = None
                self.logger.error("task %s failed: %s", task.name, exc)
        workflow.status = (
            WorkflowStatus.FAILED if failed else WorkflowStatus.COMPLETED
        )
        finished_at = utc_now()
        return WorkflowResult(
            workflow=workflow.name,
            status=workflow.status,
            tasks=dict(workflow.tasks),
            started_at=started_at,
            finished_at=finished_at,
            duration=watch.stop(),
        )


class AutomationSession:
    """Facade that wires configuration, files, logging and workflows together."""

    def __init__(
        self,
        config: Optional[RPAConfig] = None,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        self.config = (config or RPAConfig.default()).ensure_directories()
        self.logger = logger or configure_logging(self.config)
        self.files = FileManager(self.config.workspace, self.config)
        self.engine = WorkflowEngine(self.config, self.logger)

    def run_task(
        self,
        name: str,
        action: Callable[[TaskContext], Any],
        **parameters: Any,
    ) -> Any:
        task = Task(
            name=name,
            action=action,
            parameters=parameters,
            retries=self.config.default_retries,
            timeout=self.config.default_timeout,
        )
        result = self.run_workflow(Workflow("session").add_task(task), parameters)
        if not result.succeeded:
            failed = result.tasks[name]
            raise TaskExecutionError(f"task {name!r} failed: {failed.error}")
        return result.tasks[name].result

    def run_workflow(
        self,
        workflow: Workflow,
        parameters: Optional[Mapping[str, Any]] = None,
    ) -> WorkflowResult:
        return self.engine.run(workflow, parameters)


def demo() -> None:
    """Run a tiny end-to-end workflow using a throw-away workspace."""
    with TempWorkspace(prefix="rpa-demo-") as workspace:
        base = Path(workspace)
        config = RPAConfig(
            workspace=base,
            artifact_dir=base / "artifacts",
            log_dir=base / "logs",
            log_level="ERROR",
            log_to_console=False,
        )
        session = AutomationSession(config)

        def prepare(ctx: TaskContext) -> str:
            target = session.files.write_text("hello rpa\n", "input.txt")
            return str(target)

        def transform(ctx: TaskContext) -> str:
            source = Path(ctx.results["prepare"])
            target = source.with_name("output.txt")
            target.write_text(source.read_text(encoding="utf-8").upper(), encoding="utf-8")
            return str(target)

        def verify(ctx: TaskContext) -> str:
            return Path(ctx.results["transform"]).read_text(encoding="utf-8").strip()

        workflow = Workflow("demo")
        workflow.add_task(Task("prepare", prepare, timeout=5.0))
        workflow.add_task(Task("transform", transform, depends_on=("prepare",), timeout=5.0))
        workflow.add_task(Task("verify", verify, depends_on=("transform",), timeout=5.0))
        result = session.run_workflow(workflow)
        print(
            f"workflow={result.workflow} status={result.status.value} "
            f"tasks={len(result.tasks)} value={result.tasks['verify'].result!r}"
        )


if __name__ == "__main__":
    demo()

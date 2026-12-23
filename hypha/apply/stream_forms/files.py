import os

from django.core.files.base import File
from django.core.files.storage import default_storage
from django.core.serializers.json import DjangoJSONEncoder


class StreamFieldDataEncoder(DjangoJSONEncoder):
    def default(self, o):
        if isinstance(o, File):
            return {
                "name": o.name,
                "filename": o.filename,
            }
        return super().default(o)


class StreamFieldFile(File):
    """
    Attempts to mimic the behaviour of the bound fields in django models

    see django.db.models.fields.files for the inspiration
    """

    # Only None after the file has been deleted.
    name: str

    def __init__(
        self, instance, field, *args, filename=None, storage=default_storage, **kwargs
    ):
        super().__init__(*args, **kwargs)
        # Field is the wagtail field that the file was uploaded to
        self.field = field
        # Instance is the parent model object that created this file object
        self.instance = instance
        self.storage = storage
        self.filename = filename or self.basename
        self._committed = False

    def __str__(self):
        return self.filename

    @property
    def basename(self):
        return os.path.basename(self.name)

    def __eq__(self, other):
        if isinstance(other, StreamFieldFile) and self.name != other.name:
            # Stored at different paths, the content can differ even if the
            # filename and size are the same.
            return False
        if isinstance(other, File):
            return self.filename == other.filename and self.size == other.size
        # Rely on the other object to know how to check equality
        # Could cause infinite loop if the other object is unsure how to compare
        return other.__eq__(self)

    def _get_file(self):
        if getattr(self, "_file", None) is None:
            self._file = self.storage.open(self.name, "rb")
        return self._file

    def _set_file(self, file):
        self._file = file

    def _del_file(self):
        del self._file

    file = property(_get_file, _set_file, _del_file)

    def read(self, chunk_size=None):
        self.file.seek(0)
        if chunk_size:
            return super().read(chunk_size)
        else:
            return super().read()

    @property
    def path(self):
        return self.storage.path(self.name)

    @property
    def url(self):
        return self.storage.url(self.name)

    @property
    def size(self):
        if not self.exists:
            # Prevent an error for when a file doesn't exist
            return 0
        if not self._committed:
            return self.file.size
        return self.storage.size(self.name)

    def _check_exists(self):
        """Fetch modification time once; caches both existence and the time."""
        if not hasattr(self, "_exists_cache"):
            try:
                # Keep the full datetime, a date is read as midnight UTC by
                # <relative-time> and makes the file look hours older.
                self._modification_time_cache = self.storage.get_modified_time(
                    self.name
                )
                self._exists_cache = True
            except Exception:
                self._modification_time_cache = "–"
                self._exists_cache = False

    @property
    def exists(self):
        self._check_exists()
        return self._exists_cache

    @property
    def modification_time(self):
        self._check_exists()
        return self._modification_time_cache

    def serialize(self):
        return {
            "url": self.url,
            "filename": self.filename,
        }

    def open(self, mode="rb"):
        if getattr(self, "_file", None) is None:
            self.file = self.storage.open(self.name, mode)
        else:
            self.file.open(mode)
        return self

    def generate_filename(self):
        return self.name

    def save(self):
        name = self.generate_filename()
        name = self.storage.generate_filename(name)
        if not self._committed:
            self.name = self.storage.save(name, self.file)  # ty: ignore[invalid-argument-type]
        self._committed = True

    def delete(self, save=True):
        if not self:
            return
        # Only close the file if it's already open, which we know by the
        # presence of self._file
        if hasattr(self, "_file"):
            self.close()
            del self.file

        self.storage.delete(self.name)

        self.name = None
        self._committed = False

    @property
    def closed(self):
        file = getattr(self, "_file", None)
        return file is None or file.closed

    def close(self):
        file = getattr(self, "_file", None)
        if file is not None:
            file.close()

    # Attribute used by django-file-form
    is_placeholder = False

import os

from django.urls import reverse

from hypha.apply.stream_forms.files import StreamFieldFile


def generate_private_file_path(entity_id, field_id, file_name, path_start="submission"):
    path = os.path.join(path_start, str(entity_id), str(field_id))
    if file_name.startswith(path):
        return file_name

    return os.path.join(path, file_name)


class PrivateStreamFieldFile(StreamFieldFile):
    """
    Represents a file from a Wagtail/Hypha Stream Form block.
    Aside: with imports in their usual place, there could be circular imports. Deferring or delaying import to methods
    resolves the issue.
    """

    def get_entity_id(self):
        from hypha.apply.funds.models import ApplicationRevision
        from hypha.apply.projects.models.project import Project, ProjectSOW
        from hypha.apply.projects.reports.models import Report, ReportVersion

        entity_id = self.instance.pk

        if isinstance(self.instance, ApplicationRevision) or isinstance(
            self.instance, Project
        ):
            entity_id = self.instance.submission_id
        elif isinstance(self.instance, Report) or isinstance(self.instance, ProjectSOW):
            entity_id = self.instance.project.submission_id
        elif isinstance(self.instance, ReportVersion):
            # Reports are project documents.
            entity_id = self.instance.report.project.submission_id
        return entity_id

    def generate_filename(self):
        # Files from another path, e.g. stored before #4580, are copied in by
        # their basename, url() and the media view only look there.
        name = self.name if self.is_own_file() else os.path.basename(self.name)
        return generate_private_file_path(
            self.get_entity_id(),
            self.field.id,
            name,
            path_start="submission",
        )

    def is_own_file(self):
        """
        True if the file is stored directly in this instance's own folder.
        """
        entity_id = self.get_entity_id()
        if not self.name or entity_id is None:
            return False
        own_name = generate_private_file_path(entity_id, self.field.id, self.basename)
        # Reject paths that use ".." or similar to point somewhere else.
        return os.path.normpath(self.name) == self.name and self.name == own_name

    def save(self):
        # Files in storage already are kept as is, saving would make a renamed copy.
        if self.is_own_file():
            self._committed = True
            return
        super().save()

    @property
    def url(self):
        view_name = "apply:submissions:serve_private_media"
        kwargs = {
            "pk": self.get_entity_id(),
            "field_id": self.field.id,
            "file_name": self.basename,
        }
        return reverse(viewname=view_name, kwargs=kwargs)

from django import forms
from django.http import QueryDict
from django.test import TestCase
from django.urls import reverse
from django_file_form.forms import MultipleUploadedFileField
from faker import Faker

from .blocks import FormFieldBlock, FormFieldsBlock
from .forms import BlockFieldWrapper, StreamBaseForm

fake = Faker()


class TestBlocks(TestCase):
    def test_blocks_decode_none(self):
        for block in FormFieldsBlock().child_blocks.values():
            if isinstance(block, FormFieldBlock):
                with self.subTest(block=block.__class__.__name__):
                    value = block.decode(None)
                    self.assertIsNone(value)


class TestStreamBaseForm(TestCase):
    def get_form(self, **kwargs):
        form_class = type(
            "TestForm", (StreamBaseForm,), {"title": forms.CharField(required=False)}
        )
        return form_class(**kwargs)

    def get_form_with_heading(self):
        heading = BlockFieldWrapper(block=None)
        form_class = type(
            "TestHeadingForm",
            (StreamBaseForm,),
            {"title": forms.CharField(required=False), "heading": heading},
        )
        return form_class(), heading

    def test_iterating_uses_display_fields(self):
        form, heading = self.get_form_with_heading()
        fields = list(form.fields)

        self.assertIn(heading, list(form))

        self.assertNotIn("heading", fields)
        self.assertEqual(list(form.fields), fields)

    def test_fields_are_restored_when_iteration_stops_early(self):
        form, _heading = self.get_form_with_heading()
        fields = list(form.fields)

        iterator = iter(form)
        next(iterator)
        iterator.close()

        self.assertEqual(list(form.fields), fields)

    def test_stored_file_form_fields_are_ignored_as_initial(self):
        form = self.get_form(
            initial={"upload_url": "/upload/upload/", "form_id": "old-form-id"}
        )
        self.assertEqual(form["upload_url"].value(), reverse("tus_upload"))
        self.assertNotEqual(form["form_id"].value(), "old-form-id")

    def test_file_form_fields_are_not_in_cleaned_data(self):
        form = self.get_form(
            data=QueryDict("title=A+title&upload_url=/upload/&form_id=abc")
        )
        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data["title"], "A title")
        self.assertNotIn("upload_url", form.cleaned_data)
        self.assertNotIn("form_id", form.cleaned_data)

    def get_file_form(self, **kwargs):
        form_class = type(
            "TestFileForm",
            (StreamBaseForm,),
            {
                "docs": MultipleUploadedFileField(required=False),
                "notes-uploads": forms.CharField(required=False),
            },
        )
        return form_class(**kwargs)

    def test_stored_file_field_inputs_are_ignored_as_initial(self):
        form = self.get_file_form(
            initial={
                "docs-uploads": '[{"name": "stale"}]',
                "docs-metadata": '{"stale": {}}',
                "notes-uploads": "kept",
            }
        )
        self.assertEqual(form["docs-uploads"].value(), "[]")
        self.assertEqual(form["docs-metadata"].value(), "{}")
        self.assertEqual(form["notes-uploads"].value(), "kept")

    def test_file_field_metadata_is_not_in_cleaned_data(self):
        form = self.get_file_form(
            data=QueryDict("docs-uploads=[]&docs-metadata={}&notes-uploads=kept")
        )
        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data["docs-uploads"], "[]")
        self.assertNotIn("docs-metadata", form.cleaned_data)
        self.assertEqual(form.cleaned_data["notes-uploads"], "kept")

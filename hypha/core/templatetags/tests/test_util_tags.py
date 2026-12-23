"""Tests for core/templatetags/util_tags.py."""

from django import forms
from django.test import SimpleTestCase

from hypha.core.templatetags.util_tags import field_type, widget_type


class _SimpleForm(forms.Form):
    text_field = forms.CharField()
    choice_field = forms.ChoiceField(choices=[("a", "A")])
    checkbox = forms.BooleanField(required=False)


class TestWidgetType(SimpleTestCase):
    def _bound(self, field_name):
        form = _SimpleForm()
        return form[field_name]

    def test_text_field_widget_type(self):
        result = widget_type(self._bound("text_field"))
        self.assertEqual(result, "text_input")


class TestFieldType(SimpleTestCase):
    def _bound(self, field_name):
        form = _SimpleForm()
        return form[field_name]

    def test_char_field_type(self):
        result = field_type(self._bound("text_field"))
        self.assertEqual(result, "char_field")

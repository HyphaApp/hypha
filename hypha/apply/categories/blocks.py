from django import forms
from django.db.models import BLANK_CHOICE_DASH
from django.utils.functional import cached_property
from django.utils.translation import gettext_lazy as _
from wagtail.blocks import (
    BooleanBlock,
    CharBlock,
    ChoiceBlock,
    RichTextBlock,
)
from wagtail.coreutils import resolve_model_string

from hypha.apply.funds.widgets import ChoicesSelectMultipleWidget, ChoicesSelectWidget
from hypha.apply.stream_forms.blocks import OptionalFormFieldBlock

# At this many options a radio/checkbox list stops being usable, so fall back
# to a searchable Choices.js select.
SEARCHABLE_SELECT_THRESHOLD = 32


class ModelChooserBlock(ChoiceBlock):
    # Implement this block as it's referenced in the old migrations.

    def to_python(self, value):
        # ChoiceBlock.to_python() normalises the value against the choices,
        # which queries all categories for every category field each time a
        # StreamField is loaded. Category ids are stored as int or digit
        # string, so convert directly.
        if isinstance(value, str) and value.isdigit():
            return int(value)
        return value


def get_categories_as_choices():
    Category = resolve_model_string("categories.Category")
    return [(cat.id, cat.name) for cat in Category.objects.all()]


class CategoryQuestionBlock(OptionalFormFieldBlock):
    class Meta:
        template = "stream_forms/render_list_field.html"
        icon = "folder-open-1"

    category = ModelChooserBlock(required=True, choices=get_categories_as_choices)
    multi = BooleanBlock(label=_("Multi select"), required=False)
    # Overwrite field label and help text so we can defer to the category
    # as required
    field_label = CharBlock(
        label=_("Label"),
        required=False,
        help_text=_("Leave blank to use the default Category label"),
    )
    help_text = RichTextBlock(
        label=_("Help text"),
        required=False,
        help_text=_("Leave blank to use the default Category help text"),
    )

    @cached_property
    def model_class(self):
        return resolve_model_string("categories.Category")

    def get_instance(self, id):
        return self.model_class.objects.get(id=id)

    def get_field_class(self, struct_value):
        return forms.MultipleChoiceField if struct_value["multi"] else forms.ChoiceField

    def use_defaults_from_category(self, kwargs, category):
        category_fields = {"label": "name", "help_text": "help_text"}

        for field in category_fields.keys():
            if not kwargs.get(field):
                kwargs[field] = getattr(category, category_fields[field])

        return kwargs

    def widget_for_choices(self, struct_value, choices):
        # Pick widget according to number of options to maintain good usability.
        many_options = len(choices) >= SEARCHABLE_SELECT_THRESHOLD
        if struct_value["multi"]:
            return (
                ChoicesSelectMultipleWidget
                if many_options
                else forms.CheckboxSelectMultiple
            )
        return ChoicesSelectWidget if many_options else forms.RadioSelect

    def get_field_kwargs(self, struct_value):
        kwargs = super().get_field_kwargs(struct_value)
        category = self.get_instance(id=struct_value["category"])
        kwargs = self.use_defaults_from_category(kwargs, category)
        choices = list(category.options.values_list("id", "value"))
        widget = self.widget_for_choices(struct_value, choices)
        if widget is ChoicesSelectWidget:
            # A <select> auto-selects its first option, so offer an empty one.
            choices.insert(0, BLANK_CHOICE_DASH[0])
        kwargs.update({"choices": choices, "widget": widget})
        return kwargs

    def prepare_data(self, value, data, serialize):
        if not data:
            return data
        if isinstance(data, str):
            data = [data]
        category = self.get_instance(id=value["category"])
        data = category.options.filter(id__in=data).values_list("value", flat=True)
        return data

    def get_display_value(self, value):
        # Fall back on the category's own name and help text for empty values.
        category_fields = {"field_label": "name", "help_text": "help_text"}

        missing = [field for field in category_fields if not value.get(field)]
        if not missing:
            return value

        # Look the category up once, however many fields fall back on it.
        category = value["category"]
        if isinstance(category, int) or isinstance(category, str):
            category = self.get_instance(id=category)

        defaults = {
            field: getattr(category, category_fields[field]) for field in missing
        }

        # Return a copy, so that the fallbacks are never written back to the
        # stored form definition.
        block = getattr(value, "block", None)
        if block is None:
            display_value = dict(value)
        else:
            display_value = value.__class__(block, value.items())
        display_value.update(defaults)
        return display_value

    def render(self, value, context):
        return super().render(self.get_display_value(value), context)

    def get_searchable_content(self, value, data):
        return None

    def no_response(self):
        return "-"

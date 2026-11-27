from django import forms
from django.forms import inlineformset_factory

from .models import Assignment, Course, Criterion, GradingTemplate


class GradingTemplateForm(forms.ModelForm):
    class Meta:
        model = GradingTemplate
        fields = ["name"]


CriterionFormSet = inlineformset_factory(
    GradingTemplate,
    Criterion,
    fields=["aspect", "llm_prompt", "comment", "weight"],
    extra=1,
    can_delete=True,
    widgets={
        "aspect": forms.TextInput(attrs={"placeholder": "e.g. Testing"}),
        "llm_prompt": forms.Textarea(attrs={"rows": 3}),
        "comment": forms.Textarea(attrs={"rows": 3}),
        "weight": forms.NumberInput(attrs={"step": "0.5", "min": "0"}),
    },
)


class CourseForm(forms.ModelForm):
    class Meta:
        model = Course
        fields = ["name", "template"]

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["template"].queryset = GradingTemplate.objects.filter(owner=user)


class AssignmentForm(forms.ModelForm):
    class Meta:
        model = Assignment
        fields = ["name", "repository_url", "course"]

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["course"].queryset = Course.objects.filter(owner=user)

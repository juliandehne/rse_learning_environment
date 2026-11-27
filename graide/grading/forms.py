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
    fields=["aspect", "llm_prompt", "comment", "weight", "analysis_level"],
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
        self.fields["template"].queryset = GradingTemplate.objects.visible_to(user)


class AssignmentForm(forms.ModelForm):
    class Meta:
        model = Assignment
        fields = ["name", "repository_url", "course"]

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["course"].queryset = Course.objects.filter(owner=user)


class SubmissionForm(forms.Form):
    file = forms.FileField(label="Code file")

    def clean_file(self):
        from django.conf import settings
        from django.template.defaultfilters import filesizeformat

        f = self.cleaned_data["file"]
        limit = settings.GRAIDE_MAX_UPLOAD_BYTES
        if f.size > limit:
            raise forms.ValidationError(
                f"“{f.name}” is {filesizeformat(f.size)}; the limit is {filesizeformat(limit)}.")
        if f.size == 0:
            raise forms.ValidationError(f"“{f.name}” is empty.")
        data = f.read()
        f.seek(0)
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = None
        if text is None or "\x00" in text:
            raise forms.ValidationError(
                f"“{f.name}” does not look like a text file. Please upload source code saved as UTF-8 "
                "(binaries, archives and images are not supported).")
        return f


class StartGradingForm(forms.Form):
    submission = forms.ModelChoiceField(queryset=None, empty_label=None, label="Submission to grade")

    def __init__(self, *args, assignment, **kwargs):
        super().__init__(*args, **kwargs)
        qs = assignment.submissions.all()
        self.fields["submission"].queryset = qs
        self.fields["submission"].label_from_instance = (
            lambda s: f"{s.original_filename} ({s.uploaded_at:%Y-%m-%d %H:%M})")
        if not self.is_bound and qs:
            self.initial["submission"] = qs[0].pk

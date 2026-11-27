from django import forms
from django.forms import inlineformset_factory

from .models import Assignment, Course, Criterion, GradingTemplate, Submission
from .repository import RepositoryError, validate_github_url


def submission_label(submission):
    prefix = "Repository: " if submission.is_repository else ""
    return f"{prefix}{submission.original_filename} ({submission.uploaded_at:%Y-%m-%d %H:%M})"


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

    def clean_repository_url(self):
        try:
            return validate_github_url(self.cleaned_data["repository_url"])
        except RepositoryError as exc:
            raise forms.ValidationError(str(exc)) from exc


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
    include_repository = forms.BooleanField(
        required=False,
        label="Include repository evidence",
        help_text="Fetch bounded evidence from this assignment's public GitHub repository.",
    )

    def __init__(self, *args, assignment, **kwargs):
        super().__init__(*args, **kwargs)
        self.assignment = assignment
        qs = assignment.submissions.filter(source=Submission.SOURCE_UPLOAD)
        self.fields["submission"].queryset = qs
        self.fields["submission"].label_from_instance = submission_label
        if not self.is_bound and qs:
            first = qs[0]
            self.initial["submission"] = first.pk
            self.initial["include_repository"] = first.is_repository

    def clean(self):
        cleaned_data = super().clean()
        submission = cleaned_data.get("submission")
        include_repository = bool(cleaned_data.get("include_repository"))
        if submission and submission.is_repository:
            include_repository = True
            cleaned_data["include_repository"] = True
        if include_repository:
            try:
                validate_github_url(self.assignment.repository_url)
            except RepositoryError as exc:
                self.add_error("include_repository", str(exc))
        return cleaned_data


class CodeReviewForm(forms.Form):
    submission = forms.ModelChoiceField(queryset=None, empty_label=None, label="Submission to review")
    prompt = forms.CharField(label="Review instructions", required=False, max_length=4000,
                             widget=forms.Textarea(attrs={"rows": 3}))
    questions = forms.CharField(label="Questions (one per line)", required=False, max_length=4000,
                                widget=forms.Textarea(attrs={"rows": 5}))

    def __init__(self, *args, assignment, **kwargs):
        super().__init__(*args, **kwargs)
        qs = assignment.submissions.filter(source=Submission.SOURCE_UPLOAD)
        self.fields["submission"].queryset = qs
        self.fields["submission"].label_from_instance = submission_label
        if not self.is_bound and qs:
            self.initial["submission"] = qs[0].pk

    def clean_questions(self):
        questions = [line.strip() for line in self.cleaned_data["questions"].splitlines() if line.strip()]
        if len(questions) > 10:
            raise forms.ValidationError("Ask at most 10 questions.")
        return questions

    def clean(self):
        cleaned_data = super().clean()
        prompt = cleaned_data.get("prompt", "")
        questions = cleaned_data.get("questions", [])
        if not prompt.strip() and not questions:
            raise forms.ValidationError("Add review instructions or at least one question.")
        return cleaned_data

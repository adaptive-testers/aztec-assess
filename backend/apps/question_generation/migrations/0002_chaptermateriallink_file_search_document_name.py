# Generated manually for File Search grounding documentName mapping.

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("question_generation", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="chaptermateriallink",
            name="file_search_document_name",
            field=models.CharField(
                blank=True,
                default="",
                help_text=(
                    "Gemini File Search document resource name returned when this "
                    "material was imported into the chapter store (matches grounding "
                    "RetrievedContext.documentName)."
                ),
                max_length=512,
            ),
        ),
    ]

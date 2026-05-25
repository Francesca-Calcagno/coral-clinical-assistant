Markdown templates removed.

The discharge workflow does not use Markdown files as structural input. The
only source of truth for discharge-letter templates is the validated JSON under
`templates/discharge_letters_structured/`.

`draft_markdown` still exists, but it is generated output for review/display,
not a template file. If a template preview is needed, generate it from the
structured JSON with `render_template_markdown_from_json(template_json)`.

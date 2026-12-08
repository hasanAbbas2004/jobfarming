# Task prompts

One Markdown file per `/jobfarming` task (for example `import.md`, `fit.md`, `cv.md`). The skill loads only the file for the task the user asked for.

Prompts hold the instructions that need judgment. Anything that must be exact, such as validation, fact checks, fetching and rendering, belongs in the Python CLI, and the prompt calls it.

# Repository preparation

After installing and checking the updated version, use the existing SmartAttend directory. The repository should contain source, templates, static assets, the synthetic seed generator, schema, tests, documentation, dependency manifests and CI workflow.

Do **not** publish any existing SQLite database, runtime exports, environment secrets, filesystem backups, real student data, or virtual environment. The .gitignore covers these common paths, but Git cannot automatically untrack previously committed secrets.

1. Inspect `git status --short` before committing. If already a repository, inspect `git remote -v` and existing tracked files. Do not create a duplicate remote or assume the current repository is safe.
2. Verify `git ls-files` does not list data, environment secrets, backups or private uploads. If secrets were committed in history, rotate the secrets and address history before making the repository public.
3. Add screenshots of your own running UI with fictional data only, and link them in the README.
4. Run the isolated test suite and dependency audit.
5. Review the file list before staging or pushing. Create a fresh GitHub repository (private initially is simplest), commit only intended source/docs, then review CI results.
6. Publish or deploy only after you approve the repository and complete the deployment checklist.

The supplied workflow runs formatting/lint, regression checks and a vulnerability database audit. It has read-only content permissions and uses no repository secrets. GitHub repository creation, authentication, push and public exposure are separate next steps; none is performed by the installer.

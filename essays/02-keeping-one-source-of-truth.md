# Keeping One Source of Truth

*2026-12-30*

*How one small script pushes edited Markdown essays out to text-to-speech files, NotebookLM-synced Google Docs, and a static Blygger site without manual copy-pasting.*

---

Copy-pasting the same revision into four different places fails the moment a writer makes a quick fix on a busy afternoon. One copy gets updated, three copies drift out of date, and within a month nobody remembers which version is current.

The practical fix is treating the local Git repository as the single editing desk (*Why Plain Text Comes First*). Once an essay passes the local style check, a single sync command stamps today's date, updates the plain-text reading copy, rebuilds the compiled Google Doc in place so NotebookLM stays linked, and compiles the static Blygger pages with fresh cross-links and backlinks.

## Notes and sources

*Elsewhere on the workbench.* *Why Plain Text Comes First* covers why plain Markdown and Git sit underneath the rest of the workflow.

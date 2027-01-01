# Keeping Short Notes Separate From Long Essays

*2026-12-31*

*Short workbench dispatches live on their own `/notes/` page and `/notes/feed.xml` feed so the main Blyg feed stays strictly a scannable stream of essay summary cards.*

---

Long essays and short notes behave differently inside a feed reader. Dropping a 2,500-word draft straight into an RSS or Blygger Studio timeline buries the main point under a wall of text, while mixing casual status notes into an essay index muddies the library.

This starter splits the two streams at build time. Long essays publish in full on `/f/<slug>/` while emitting short summary cards in `items/*.json` and `feed.xml` pointing back to the full piece (*Why Plain Text Comes First*, *Keeping One Source of Truth*). Short notes marked `"role": "note"` stay on `/notes/` with their own standalone feed at `/notes/feed.xml`.

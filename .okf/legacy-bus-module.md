---
type: Analysis
title: Legacy bus booking module of TSV Blaichach
description: How the PHP bus booking of the in-house CMS worked, where its data lives, and which defects the new application must not copy.
tags: [legacy, turnen-blaichach, migration]
timestamp: 2026-10-23T00:00:00Z
---

# Where it lives

- Code: `jaypee-solutions/tk-cms`, `sites/turnen-blaichach/cms/admin/modules/CUSTOM_busregistrierung.php`
  (booking form, overlap check, delete, mails) and `src/cms/admin/modules/CUSTOM_busliste.php`
  (read-only list).
- Pages: CMS entry 271 (module `CUSTOM_busregistrierung`, parameters `email=bus@tsv-blaichach.de`,
  `target_id=127`, `admins_id=1,2,7`), entry 325 (public Belegungsplan, `CUSTOM_busliste`),
  entry 270 (public "Sportbus" page with key holders and the Kreisjugendring fallback bus),
  entry 344 (link page).
- Menus: 125 Sportbus (public), 126 Busreservierung (password protected for the external user
  groups 1 Trainer, 2 Abteilungsleiter, 5 Busreservierung), 127 Busregistrierungen (hidden
  container of the bookings).

# Data model of the old module

A booking is a row of the CMS content table `cms` linked to menu 127 through `cms_to_menu`.

| Column | Meaning |
|---|---|
| `gueltig_von`, `gueltig_bis` | start and end, closed interval |
| `de_ueberschrift` | name of the registrar (first and last name of the external user) |
| `keywords` | driver |
| `description` | department, free text |
| `de_text` | purpose, `nl2br(strip_tags())` |
| `modules_data_1` | id of the external user who booked |
| `datum` | creation time |

Deleting removes only the `cms_to_menu` row. Rows without link are deleted bookings (24 in the
dump of 2026-10-22).

# Numbers (dump of 2026-10-22)

186 linked bookings, first start 2026-01-04, last created 2026-10-19; 168 starts in 2026, 17 in
2027, 1 in 2028; 7 distinct bookers; 16 department spellings; 40 current or future on
2026-10-23. Group Busreservierung: 20 external users, 14 online with an e-mail address.

# Rules

Date `DD.MM.YYYY`, missing year is the current year, missing "to" date is the "from" date, missing
times mean 00:00 to 23:59 ("ganztags"), end 23:59 displays "open end". Four overlap conditions on
closed intervals. Only owner or admin may delete. Mail to `bus@tsv-blaichach.de` on create and
delete.

# Defects

See section 5.3 of [the PRD](../docs/PRD.md): unreliable future check (`date("YmdHm")` uses the
month as minutes), closed intervals, no transaction around check and insert, free-text
departments, no edit, half delete, no booker confirmation, driver names on the public page.

# Extract

The 40 current and future bookings were exported to
`turnen-blaichach-bus-bookings-from-2026-10-23.csv` (semicolon separated, UTF-8 with
BOM). The columns are id, von, bis, gebucht_von, fahrer, abteilung, hinweis, angelegt_am,
benutzer_id. It contains personal data and is not part of this repository.

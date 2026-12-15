# 🏍️ PitStop Log

<a href="#english"><img src="https://flagcdn.com/w40/gb.png" width="32" alt="English"></a> <a href="README.fr.md"><img src="https://flagcdn.com/w40/fr.png" width="32" alt="Français"></a>

[![GitHub release](https://img.shields.io/github/v/release/Djivouille/PitStop_Log)](https://github.com/Djivouille/PitStop_Log/releases)
[![Pre-release](https://img.shields.io/github/v/release/Djivouille/PitStop_Log/include_prereleases?label=pre-release&color=orange)](https://github.com/Djivouille/PitStop_Log/releases)
[![License](https://img.shields.io/badge/license-free%20to%20use-green)](#license)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.11%2B-41bdf5?logo=homeassistant&logoColor=white)](https://www.home-assistant.io/)
[![Stars](https://img.shields.io/github/stars/Djivouille/PitStop_Log?style=social)](https://github.com/Djivouille/PitStop_Log/stargazers)

---

<a id="english"></a>

# 🏍️ PitStop Log (English)

**PitStop Log** is a custom Home Assistant integration that acts as a
**digital multi-vehicle maintenance logbook** 🚗 (motorcycles, cars, campervans…).

> 💡 *Philosophy: add a vehicle to your garage, and incidentally manage its maintenance.*

## 📑 Table of contents

- [✨ Features](#features)
- [📦 Installation](#installation)
- [⚙️ Configuration](#configuration)
- [🃏 Lovelace card](#lovelace-card)
- [📊 Sensors](#sensors)
- [🛠️ Services](#services)
- [🏷️ Brands and logos](#brands-and-logos)
- [🧰 Nature templates](#plan-templates)
- [🗺️ Roadmap](docs/ROADMAP.md)
- [🤝 Contributing](#contributing)
- [💾 Data storage](#data-storage)
- [🗂️ Repository structure](#repository-structure)
- [📜 Versioning](#versioning)
- [📄 License](#license)

<a id="features"></a>

## ✨ Features

- 🚙 **Multi-vehicle management** from the Home Assistant UI: type,
  brand (dropdown with logo), model, model year, purchase date,
  registration, odometer and vehicle photo (uploaded from the UI,
  stored locally).
- 📝 **Logbook entry from the card**: “+ Add a logbook entry” button —
  date, odometer, **multiple natures** (checkboxes: oil change, filters,
  tires…), cost and **invoice (photo or PDF)** stored locally.
- 🔄 **Editable maintenance logbook**: every logbook entry can be
  edited or deleted from the card; odometer readings created by a
  maintenance entry are identified and protected.
- 📅 **Upcoming maintenance**: due by km and/or months interval, automatic
  remaining calculation and alert status on 4 levels — `Not urgent` 🟢, `Urgent` 🟡, `Very urgent` 🟠, `Past Due` 🔴,
  `Overdue` 🔴. Recording a maintenance **automatically resets** the
  matching natures.
- 🛠️ **Full editing from the UI** (Options Flow): vehicle metadata,
  maintenance natures and maintenance logbook — no YAML.
- 📊 **Odometer history**: every reading (manual or from a maintenance)
  feeds the history; click the cell → native Home Assistant chart.
- 🛞 **Recommended tyre pressures (front/rear, bar)** stored per vehicle: config flow, service `pitstop_log.update_tire_pressure`, dedicated card block on the odometer line, PDF cover page.
- 🌍 **Bilingual UI** 🇫🇷/🇬🇧 — integration **and** Lovelace card, extensible by translation.

- 🖨️ **Full PDF export of the logbook**: cover page (photo + configured info),
  table of all entries, then attachments page by page (full-page images,
  invoice PDFs merged page by page) — generated **100% server-side in pure
  Python (no dependency, fully offline)**, written to `/local/pitstop_log/exports/`.
- 📅 **Dates in the card follow the Home Assistant locale** (FR `DD/MM/YYYY`,
  EN `MM/DD/YYYY`, otherwise ISO `YYYY-MM-DD`); the backend and services keep ISO dates.

<a id="installation"></a>

## 📦 Installation

> Requires Home Assistant **2026.11** or newer (built-in Marketplace).

1. **Settings** → **Marketplace** → **⋮** menu → **Custom repositories**.
2. Add the repository:
   - URL: `https://github.com/Djivouille/PitStop_Log`
   - Category: **Integration**
3. Open the **PitStop Log** page → **Download**.
4. **Restart Home Assistant**.
5. **Settings** → **Devices & services** → **Add integration** →
   search for **PitStop Log** and follow the wizard (see [⚙️ Configuration](#configuration)).

> 🧪 To receive beta versions: repository page → **⋮** → enable
> **“Include pre-releases”**.

<a id="configuration"></a>

## ⚙️ Configuration

1. **Settings** → **Devices & services** → **Add integration** → **PitStop Log**.
2. Follow the wizard: *type/brand/model*, then the rest
   (name, year, purchase, registration, odometer, photo) then the
   **maintenance nature definition** (shown and customizable on screen).
3. ➕ Repeat for each vehicle in your garage.
4. To manage a vehicle: its page → **Configure**:
   - ✏️ **Edit vehicle**: name, type, brand, model, year, purchase, registration, tyre pressures (front/rear, bar), odometer;
   - 📅 **Maintenance natures**: add / edit / delete;
   - 🧰 **Nature templates**: one-click typical natures for the vehicle type
     (motorcycle, car, campervan), without duplicating existing natures
     (template content viewable at `/local/pitstop_log/plan_templates.json`,
     gallery: [nature templates](docs/plan_templates.md));
   - 🔔 **Reminders**: custom Urgent / Very urgent thresholds (days and km) — Past Due always on top;
   - 🗂️ **Maintenance logbook**: edit / delete.

<a id="lovelace-card"></a>

## 🃏 Lovelace card

The integration ships a custom card showing the whole vehicle: brand
logo (with a default icon when missing), photo, odometer, maintenance
status, upcoming natures, recent logbook entries — and lets you **edit
everything directly from the card**:

- ⚙️ gear icon on the Odometer cell → readings (add, ✎ edit, ✖ delete);
- ⚙️ gear icon in the header → brand, model, year, photo, registration, purchase date, tyre pressures (front/rear, bar);
- 🛞 separate « Tyre pressure F/R » block on the same line as the Odometer block, plus a « Next MOT » block applying the French rules: last MOT in the logbook + 2 yrs (car) / 3 yrs (motorcycle), collector vehicle (30+ yrs) every 5 yrs, exempt before 1960, and first MOT = registration + 4/5 yrs when no MOT in the logbook yet (red when overdue), showing the configured pressures in bars (edit them via the header gear);
- ➕ “Add a logbook entry” button → full form (multiple natures, invoice);
- ⚙️ gear icon on the logbook section → full logbook management;
- 🖨️ printer icon on the logbook section → **PDF export** of the whole logbook, generated server-side (pure Python, no dependency): cover page with photo & vehicle info, table of all entries, then one page per attachment (full-page images, invoice PDFs merged page by page). The PDF is written to `/local/pitstop_log/exports/` and opened in a new tab;
- ⚙️ gear icon on the upcoming natures section → add / ✎ edit / ✖ delete maintenance natures;
- 🖱️ click the Odometer cell → native Home Assistant chart.

**Dates** in the card forms are entered and displayed in the Home Assistant
locale (FR: `JJ/MM/AAAA`, EN: `MM/DD/YYYY`, other: `YYYY-MM-DD`); the backend
and the services keep ISO `YYYY-MM-DD`.

**Setup (once)**:

1. Settings → Dashboards → **⋮** menu → **Resources** → **Add**:
   - URL: `/local/pitstop_log/lovelace/pitstop-card.js`
   - Type: **JavaScript module**
2. Reload the page (F5).

**Usage**: Edit → add card → **“PitStop Log”**. The visual editor offers a
dropdown listing your vehicles (device names) and an optional title —
**no YAML**. The JS file is copied automatically to
`/config/www/pitstop_log/lovelace/` at startup **and on every integration
reload**, and a `version.txt` probe file is written next to it.

**After a HACS update** (the Lovelace card does not refresh by itself):
1. **Reload the integration**: Settings → Devices & services → PitStop Log → ⋮ → **Reload** (this copies the new `pitstop-card.js` into `/config/www/pitstop_log/`);
2. then press **Ctrl+F5** (Cmd+Shift+R on Mac) once on the dashboard to purge the browser cache of the JS resource. The card also self-checks `version.txt` on load and reloads the dashboard automatically when it detects a newer card.

Displayed natures are translated via `plan_names` (`locales/<lang>.json`):
the stored name stays the stable ID, only the display changes.

<a id="sensors"></a>

## 📊 Sensors

| Sensor | Description |
|---|---|
| 📏 Odometer | Current odometer (km), with reading history in attributes. |
| 🔧 Next maintenance | Most urgent status (`Not urgent` / `Urgent` / `Very urgent` / `Past Due`), with natures, the vehicle type's template (`plan_template`) and the full logbook in attributes. |
| 📅 One per nature | Nature status with `km_remaining`, `days_remaining`, `due_km`, `due_date`. |
| 🖼️ Vehicle photo (image) | Uploaded photo, visible on the device page and dashboards. |
| 🏷️ Brand logo (image) | Brand logo, visible on the device page and dashboards. |

<a id="services"></a>

## 🛠️ Services

| Service | Purpose |
|---|---|
| `pitstop_log.update_odometer` | Update the odometer (optional dated reading). |
| `pitstop_log.delete_odometer_point` | Delete a reading from the history. |
| `pitstop_log.update_registration` | Update the registration. |
| `pitstop_log.update_purchase_date` | Update the first registration date. |
| `pitstop_log.update_tire_pressure` | Set the recommended tyre pressures (front/rear, in bar; empty value clears the field). |
| `pitstop_log.update_brand_model` | Brand, model, year, photo, registration, purchase. |
| `pitstop_log.add_maintenance_done` | Add a logbook entry (multiple natures, invoice, nature reset). |
| `pitstop_log.update_maintenance` | Edit a logbook entry. |
| `pitstop_log.delete_maintenance` | Delete a logbook entry. |
| `pitstop_log.add_maintenance_plan` | Add a periodic maintenance nature. |
| `pitstop_log.update_maintenance_plan` | Edit a maintenance nature (name, km/month intervals). |
| `pitstop_log.delete_maintenance_plan` | Delete a maintenance nature (logbook entries kept). |
| `pitstop_log.export_pdf` | Generates the full logbook PDF (cover, table, attachments incl. merged invoice PDFs) into `www/pitstop_log/exports/`, served at `/local/pitstop_log/exports/`. |

Example — add a logbook entry with an invoice:

```yaml
service: pitstop_log.add_maintenance_done
data:
  vehicle_id: "yamaha_mt07"
  date: "2025-05-01"
  km: 15432
  actions: ["Oil change", "Oil filter"]
  cost: 89.5
```

> 💡 An invoice can be provided as base64 via `invoice_base64` (photo or
> PDF): it is saved to `/config/www/pitstop_log/invoices/`.

<a id="brands-and-logos"></a>

## 🏷️ Brands and logos

The brand list is defined in `brands.json` (separate file): common
motorcycles, cars and campervans, each with its SVG logo stored
**locally** (no external CDN). Logos are copied automatically to
`/config/www/pitstop_log/brands/` at startup.

> 🖼️ **[Brand logo gallery](docs/logos.md)** — browse all brands and the
> ones still missing a logo (page generated automatically from `brands.json`).

To add a brand: drop its SVG in `brands/` and edit `brands.json`:

```json
"My Brand": {"logo": "/local/pitstop_log/brands/mybrand.svg", "category": "moto", "label": "My Brand"}
```

<a id="plan-templates"></a>

## 🧰 Nature templates

Maintenance nature templates per vehicle type (motorcycle, car, campervan,
other) are defined in `plan_templates.json` (separate file). They are
applied with one click when creating a vehicle or from **Configure**,
never overwriting existing natures, which remain editable afterwards.
The runtime copy is served at `/local/pitstop_log/plan_templates.json`.

> 🧰 **[Nature templates gallery](docs/plan_templates.md)** — browse all templates
> by vehicle type: displayed names (FR/EN), stored name, slug and intervals
> (page generated automatically from `plan_templates.json`).

To add or edit a template: edit `plan_templates.json` (nature names must stay
in `maintenance_types.json`), then regenerate the gallery:

```bash
python3 scripts/generate_templates_page.py
```

<a id="roadmap"></a>

## 🗺️ Roadmap

Fixes, upcoming features and priorities: see **[docs/ROADMAP.md](docs/ROADMAP.md)**.

<a id="contributing"></a>

## 🤝 Contributing

Most additions are made **by simple Pull Request, without touching code**:
translations 🌍, brands + logos 🏷️, maintenance natures 🔧.
See **[CONTRIBUTING.md](CONTRIBUTING.md)** for the process and the
verification scripts.

> ✅ CI checks every PR: Python/JS syntax, JSON validity, translation
> consistency, brands/logos, version format, logos page up to date.
> A PR is only merged when all jobs are green.

<a id="data-storage"></a>

## 💾 Data storage

- 🗄️ Data (vehicles, natures, logbook): `.storage/pitstop_log` (JSON,
  managed by Home Assistant's `Store`).
- 🧾 Invoices: `/config/www/pitstop_log/invoices/`
- 📷 Vehicle photos: `/config/www/pitstop_log/photos/`
- 🖨️ PDF exports: `/config/www/pitstop_log/exports/` (served at `/local/pitstop_log/exports/`)

<a id="repository-structure"></a>

## 🗂️ Repository structure

```
custom_components/pitstop_log/
├── manifest.json
├── __init__.py, const.py, config_flow.py, coordinator.py, sensor.py, image.py
├── pdf_export.py           ← server-side PDF export (pure Python, no dependency)
├── services.yaml, strings.json, icons.json
├── brands.json             ← brands + logos
├── maintenance_types.json  ← maintenance natures
├── plan_templates.json     ← nature templates per vehicle type
│                            (display names translated via `plan_names` in translations/)
├── brands/                 ← SVG logos
├── locales/                ← card translations (fr, en)
├── translations/           ← integration translations (fr, en)
└── lovelace/pitstop-card.js
```

<a id="versioning"></a>

## 📜 Versioning

Versions follow **semantic versioning**:

- 🏷️ **`MAJOR.MINOR.PATCH`** (e.g. `0.1.0`): **production** releases;
- 🧪 **`MAJOR.MINOR.PATCH-beta.N`**: **test** releases (pre-releases).
  Strict semver: no leading zero (`beta.1`…`beta.9`, then `beta.10`… — two
  digits from beta.10 on). HACS/HA reject a manifest with e.g. `beta.01`.

**Cycle**: new features are released as `-beta.N`; after validation, the
stable version is published. `1.0.0` will come when the target feature set
is reached. GitHub releases are created automatically by the repository
workflow on every version change.

<a id="license"></a>

## 📄 License

Provided as-is, without warranty. Free to use.

---

☕ Do you like PitStop Log? [![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/C8U82AST4R)

---

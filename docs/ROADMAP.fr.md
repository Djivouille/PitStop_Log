# 🗺️ Feuille de route — PitStop Log

<a href="ROADMAP.md"><img src="https://flagcdn.com/w40/gb.png" width="32" alt="English"></a>

Dernière mise à jour : **v0.4.7-beta.1** (branche `main`)

Priorités : **P1** = à faire maintenant · **P2** = ensuite · **P3** = plus tard / idée

## 🐛 Fix (bugs)

Rien pour l'instant — [ouvre une issue](https://github.com/Djivouille/PitStop_Log/issues) si tu en trouves un.

## ✨ Features

### P1 — maintenant
- [ ] Listée directement dans le Marketplace HACS (boutons bleus « Open marketplace repository on my HA » / « Add integration to my HA ») : soumettre le dépôt à `hacs/default`, plus besoin de dépôt personnalisé

### P2 — ensuite
- [ ] Unités préférées (`preferences_units`) : km/miles, L/gal
- [x] **Coût affiché avec 2 décimales par défaut partout** : export PDF (`89,50 €` en FR / `89.50 €` en EN — tableau + récap total/moyenne, PR #89) et carte Lovelace — les 2 tableaux d'historique + repli impression via `psFmtCost()` (2 décimales, virgule FR / point EN), pré-remplissage de l'éditeur avec 2 décimales (PR #92)
- [x] **Champ coût : saisir les centimes avec un point OU une virgule** (ex. `89.50` / `89,50`) — champ coût de la carte passé en `type="text" inputmode="decimal"` (virgule normalisée en point à la sauvegarde, valeur invalide/négative rejetée avec message d'erreur, placeholder localisé `0,00`/`0.00`, pré-remplissage à 2 décimales), champ coût du config flow en `text_selector` + coercion dans le handler (`coerce_optional_float`) avec erreur `invalid_cost`, schémas de services idem ; sélecteurs `services.yaml` passés en `text` (PR #93)
- [x] **Saisie des dates avec un calendrier** (date picker) dans la carte Lovelace pour tous les champs de type date (`#ps-date` / `#ps-pdate` / `#ps-m-date`) : `input type="date"` natif — le navigateur affiche le calendrier et `.value` est toujours en ISO `AAAA-MM-JJ` (backend inchangé) ; pré-remplissage en ISO, `placeholder` conservé comme indice de format pour les navigateurs sans support date, et `psDateInputValue()` retombe sur le parsing texte localisé dans ce cas (PR #94)
- [x] **Page historique du PDF : TOUTES les natures d'entretien affichées** — retour à la ligne sur plusieurs lignes, hauteur de ligne variable, plus de troncature « … » (PR #84)
- [x] **PDF : tri du plus récent au plus ancien** — tableau historique et pages des pièces jointes dans le même ordre, entrées sans date en dernier (PR #85)
- [x] **Logo de la marque sur la page de garde du PDF** (1re page, en haut à droite, 36 pt) : le SVG de `brands/` est converti en chemins vectoriels PDF par un mini-convertisseur SVG 100% Python pur dans `pdf_export.py` (paths M/L/H/V/C/S/Q/T/A/Z, transforms, fill/stroke/fill-rule) — les 62 logos de marques vérifiés (PR #87)
- [ ] Suivi du gonflage : dernière / prochaine vérification de gonflage des pneus
- [ ] Suivi du graissage de chaîne : dernier graissage + prochaine échéance (intervalle km / date)
- [ ] **Numéro de VIN** dans « Modifier le véhicule » : stocké par véhicule, affiché dans l'éditeur de véhicule et sur la page de garde du PDF
- [x] Renommer « date d'achat (mise en service) » en « **date de 1ère immatriculation** » — clé stockée migrée vers `first_registration_date` (repli sur l'ancienne `purchase_date`, migration du store + `entry.data` au chargement, le capteur expose les 2 attributs), libellés FR/EN à jour partout (config flow, carte, services, page de garde PDF), `update_brand_model` accepte les 2 clés, service `update_purchase_date` conservé pour compatibilité (PR #97)

### P3 — plus tard
- [ ] Scan de factures (OCR / IA) : extraction auto de la date, du kilométrage, du garage et des pièces remplacées depuis une photo
- [ ] Icônes par nature d'entretien dans le carnet (batterie 🔋, freins 🛑, vidange 🛢️…) — mapping `nature_icons` (slug → icône `mdi:`), affiché dans la carte Lovelace, les capteurs et le config flow

## ✅ Livré
- [x] **Carte Lovelace** (`0.4.7-beta.1`) : coûts toujours affichés à 2 décimales (PR #92), champ coût au point OU à la virgule — carte, config flow et services (PR #93), date picker calendrier natif sur tous les champs date `#ps-date` / `#ps-pdate` / `#ps-m-date` (PR #94)
- [x] **Export PDF complet du carnet d'entretien** (pratique pour la revente du véhicule) : page de garde (photo + infos configurées), tableau de toutes les entrées, puis pièces jointes page par page (images pleine page, factures PDF fusionnées page par page ; repli en page-lien) — 100% côté serveur en Python pur, sans dépendance, hors-ligne — `pdf_export.py` + service `pitstop_log.export_pdf`, sortie dans `/local/pitstop_log/exports/` (stable `0.4.3`, mergeur renforcé `0.4.4-beta.1`)
- [x] **Affinages PDF** (`0.4.6-beta.6`) : les photos conservent leur orientation portrait EXIF (orientations 1–8 gérées), et le tableau historique se termine par un **récapitulatif total des coûts + moyenne annuelle** aligné sur la colonne Coût
- [x] **Pack PDF** (`0.4.6`) : page historique avec TOUTES les natures (retour à la ligne, plus de « … »), historique + pièces jointes triés du plus récent au plus ancien, logo de la marque (SVG→vectoriel) sur la page de garde, coûts toujours à 2 décimales avec séparateur localisé (FR `89,50 €` / EN `89.50 €`)
- [x] **Rappels à 4 statuts** (`Pas urgent` / `Urgent` / `Très urgent` / `En retard`) avec **seuils personnalisables par véhicule** (étape options « Rappels »), prochaine échéance calculée et affichée sur chaque nature, section triée par échéance réelle, colonnes reste (km) / jours restants (`0.4.2-beta.1` → `0.4.2-beta.6`)
- [x] **Natures d'entretien modifiables depuis la carte Lovelace** (ajout / modification / suppression) — services `update_maintenance_plan` / `delete_maintenance_plan` (`0.4.1-beta.6`)
- [x] **Gabarits de natures par type de véhicule** (moto / voiture / camping-car / autre) + galerie générée [docs/plan_templates.md](plan_templates.md) (`0.4.0-beta.5`)
- [x] Renommage « entretien / historique » → « carnet d'entretien » (FR) / « Maintenance logbook » (EN), et « plan » → « nature d'entretien » dans l'UI — traductions FR/EN + carte Lovelace
- [x] **Dates de la carte au format de la locale Home Assistant** (FR `JJ/MM/AAAA`, EN `MM/DD/YYYY`, sinon ISO) ; backend et services restent en ISO
- [x] Galerie de logos de marques [docs/logos.md](logos.md) + 22 nouveaux logos
- [x] **Bloc « Prochain CT »** sur la ligne kilométrage de la carte avec les règles FR (voiture +2 ans / moto +3 ans / collection 5 ans / exonération avant 1960, 1er CT = mise en circulation + 4/5 ans), en rouge si dépassé ; gabarit moto : CT tous les 36 mois
- [x] **Pressions de pneus recommandées (AV/AR, bar)** en champs véhicule (création/édition, service `pitstop_log.update_tire_pressure`, éditeur carte Lovelace + bloc pression pneus dédié sur la ligne kilométrage (édition via la roue de l'en-tête), page de garde PDF) + **22 nouveaux logos de marques** (Aprilia, Benelli, CFMoto, GasGas, Harley-Davidson, Kawasaki, Moto Guzzi, Piaggio, Royal Enfield, Triumph, Abarth, Alfa Romeo, BYD, Cupra, Land Rover, Lexus, Mercedes-Benz, Burstner, Carthago, Elnagh, Hymer, Weinsberg)

## ❌ Abandonné
- Notion de « garage » (« mon garage », « voici les véhicules que tu as dans ton garage ») — abandonnée après prototypage

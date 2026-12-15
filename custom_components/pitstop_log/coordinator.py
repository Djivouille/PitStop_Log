"""Coordinateur central de PitStop Log.

Centralise les données persistées (véhicules, plans d'entretien, historique),
le calcul des échéances et la mise à jour des capteurs.
"""

from __future__ import annotations

import base64
import calendar
import logging
import os
import shutil
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.util import slugify
from homeassistant.util import dt as dt_util

from .const import (
    DOMAIN,
    CONF_FIRST_REGISTRATION_DATE,
    CONF_PURCHASE_DATE,
    get_first_registration_date,
    CONF_REMINDER_URGENT_DAYS,
    CONF_REMINDER_VERY_URGENT_DAYS,
    CONF_REMINDER_URGENT_KM,
    CONF_REMINDER_VERY_URGENT_KM,
    REMINDER_DEFAULTS,
    PHOTOS_DIR,
    PHOTOS_URL_PREFIX,
    STATUS_NOT_URGENT,
    STATUS_URGENT,
    STATUS_VERY_URGENT,
    STATUS_PAST_DUE,
    plan_template_for_type,
)

_LOGGER = logging.getLogger(__name__)

# Pression de pneu valide (bar) : strictement positive, plafond de s\u00e9curit\u00e9
TirePressure = float | int | None


def validate_tire_pressure(value: Any, field: str = "") -> float | None:
    """Valide une pression de pneu (bar).

    Renvoie le float valid\u00e9, ou None si la valeur est vide (effacement).
    L\u00e8ve HomeAssistantError si hors plage (0, 10] bar.
    """
    if value is None or value == "":
        return None
    try:
        pressure = float(value)
    except (TypeError, ValueError) as err:
        raise HomeAssistantError(
            f"Pression invalide ({value}) : nombre attendu en bar"
        ) from err
    if pressure == 0:
        return None  # 0 = efface le champ
    if not 0 < pressure <= 10:
        raise HomeAssistantError(
            f"Pression hors plage ({pressure} bar) : attendu entre 0 et 10 bar exclus"
            + (f" ({field})" if field else "")
        )
    return pressure


def _as_int(value: Any) -> int | None:
    """Entier ou None (données legacy parfois stockées en str)."""
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _add_months(base: date, months: int) -> date:
    """Ajouter des mois calendaires à une date (ex. 31/01 + 1 mois -> 28/02)."""
    month_index = base.month - 1 + months
    year = base.year + month_index // 12
    month = month_index % 12 + 1
    day = min(base.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


DEFAULT_SAVE_DELAY = 30  # Secondes avant écriture différée sur le disque


def _write_file(path: str, payload: bytes) -> None:
    """Écrire des octets sur le disque (exécuté hors boucle d'événements)."""
    with open(path, "wb") as file:
        file.write(payload)


async def async_save_uploaded_photo(
    hass: HomeAssistant, file_id: str, vehicle_id: str
) -> str:
    """Copier une photo téléversée vers www et retourner son URL locale.

    L'identifiant de fichier est fourni par le sélecteur file du flux de
    configuration ; le fichier temporaire est consommé et supprimé par
    l'API file_upload de Home Assistant.
    """
    from homeassistant.components.file_upload import process_uploaded_file

    photos_dir = os.path.join(hass.config.path(), PHOTOS_DIR)
    os.makedirs(photos_dir, exist_ok=True)
    with process_uploaded_file(hass, file_id) as file_path:
        # Extension sécurisée, .jpg par défaut
        ext = file_path.suffix.lower()
        if not ext or not ext.isalnum() or len(ext) > 6:
            ext = ".jpg"
        target = os.path.join(photos_dir, f"{vehicle_id}{ext}")
        await hass.async_add_executor_job(shutil.copyfile, file_path, target)
    return f"{PHOTOS_URL_PREFIX}/{vehicle_id}{ext}"


async def async_get_or_create_coordinator(
    hass: HomeAssistant,
) -> PitStopDataUpdateCoordinator:
    """Retourner le coordinateur, en le créant et chargeant s'il est absent.

    Garantit que le coordinateur existe même si le flux de configuration est
    démarré avant l'appel à async_setup de l'intégration.
    """
    if DOMAIN not in hass.data:
        hass.data[DOMAIN] = {}
    if "coordinator" not in hass.data[DOMAIN]:
        coordinator = PitStopDataUpdateCoordinator(hass)
        await coordinator.async_load()
        hass.data[DOMAIN]["coordinator"] = coordinator
    return hass.data[DOMAIN]["coordinator"]


class PitStopDataUpdateCoordinator:
    """Coordinateur de données pour PitStop Log.

    Ne dérive pas de DataUpdateCoordinator car il n'y a aucune source
    externe à interroger : les données sont locales et modifiées par
    des services. La méthode async_refresh() force simplement les
    entités à se recharger depuis les données en mémoire.
    """

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialiser le coordinateur et le stockage persistant."""
        self.hass = hass
        self.store: Store = Store(hass, 1, "pitstop_log")
        self.data: dict[str, Any] = {"vehicles": {}, "plans": {}, "history": []}
        self._listeners: list[Any] = []

    async def async_load(self) -> None:
        """Charger les données depuis le stockage persistant."""
        stored = await self.store.async_load()
        if isinstance(stored, dict):
            self.data = {
                "vehicles": stored.get("vehicles", {}),
                "plans": stored.get("plans", {}),
                "history": stored.get("history", []),
            }
            # Migration : amorcer l'historique du kilométrage des véhicules existants
            migrated = False
            for vehicle_id, vehicle in self.data["vehicles"].items():
                self._ensure_odometer_history(vehicle_id)
                # Migration 0.4.7 : purchase_date -> first_registration_date
                if isinstance(vehicle, dict) and CONF_PURCHASE_DATE in vehicle:
                    if CONF_FIRST_REGISTRATION_DATE not in vehicle:
                        vehicle[CONF_FIRST_REGISTRATION_DATE] = vehicle[CONF_PURCHASE_DATE]
                    vehicle.pop(CONF_PURCHASE_DATE, None)
                    migrated = True
            if migrated:
                await self.async_save()
            # Migration : renseigner created_odometer des plans créés avant 0.4.2-beta.6
            try:
                if self._backfill_created_odometer():
                    await self.async_save()
            except Exception:
                _LOGGER.exception(
                    "Migration created_odometer ignorée (données illisibles)"
                )

    async def async_save(self) -> None:
        """Écrire les données sur le disque (écriture différée)."""
        await self.store.async_save(self.data)

    async def async_refresh(self) -> None:
        """Notifier les écouteurs (capteurs) que les données ont changé."""
        for callback in list(self._listeners):
            callback()

    def add_listener(self, callback: Any) -> None:
        """Ajouter un écouteur appelé lors d'un rafraîchissement."""
        self._listeners.append(callback)

    # ------------------------------------------------------------------
    # Véhicules
    # ------------------------------------------------------------------
    def get_vehicle(self, vehicle_id: str) -> dict[str, Any] | None:
        """Retourner un véhicule par son identifiant."""
        return self.data["vehicles"].get(vehicle_id)

    def find_vehicle_id(self, name_or_id: str) -> str | None:
        """Retrouver l'identifiant d'un véhicule par nom ou identifiant."""
        if name_or_id in self.data["vehicles"]:
            return name_or_id
        for vid, vehicle in self.data["vehicles"].items():
            if slugify(vehicle.get("name", "")) == slugify(name_or_id):
                return vid
        return None

    def set_vehicle(self, vehicle_id: str, vehicle: dict[str, Any]) -> None:
        """Créer ou mettre à jour un véhicule."""
        previous = self.data["vehicles"].get(vehicle_id)
        self.data["vehicles"][vehicle_id] = vehicle
        # Historique du kilométrage : amorcé s'il n'existe pas encore
        # (1re valeur : date de mise en service, km 0)
        self._ensure_odometer_history(vehicle_id)
        # Le kilométrage a changé via l'interface : point d'historique
        if (
            previous is not None
            and previous.get("odometer") != vehicle.get("odometer")
            and vehicle.get("odometer") is not None
        ):
            self._append_odometer_point(vehicle_id, vehicle["odometer"])

    def _ensure_odometer_history(self, vehicle_id: str) -> None:
        """Amorcer l'historique du kilométrage s'il est absent."""
        vehicle = self.get_vehicle(vehicle_id)
        if vehicle is None or vehicle.get("odometer_history"):
            return
        start_date = get_first_registration_date(vehicle) or date.today().isoformat()
        history = [{"date": start_date, "km": 0}]
        odometer = vehicle.get("odometer") or 0
        if odometer > 0:
            history.append({"date": date.today().isoformat(), "km": odometer})
        vehicle["odometer_history"] = history

    def _append_odometer_point(self, vehicle_id: str, km: int) -> None:
        """Ajouter (ou remplacer pour le même jour) un point de kilométrage."""
        vehicle = self.get_vehicle(vehicle_id)
        if vehicle is None:
            return
        history: list[dict[str, Any]] = vehicle.setdefault("odometer_history", [])
        today = date.today().isoformat()
        # Un seul point par jour : le dernier du jour remplace le précédent
        history = [point for point in history if point.get("date") != today]
        history.append({"date": today, "km": km})
        history.sort(key=lambda point: point.get("date", ""))
        vehicle["odometer_history"] = history

    def get_odometer_history(self, vehicle_id: str) -> list[dict[str, Any]]:
        """Retourner l'historique du kilométrage (dates croissantes)."""
        vehicle = self.get_vehicle(vehicle_id)
        if vehicle is None:
            return []
        history = list(vehicle.get("odometer_history") or [])
        history.sort(key=lambda point: point.get("date", ""))
        return history

    async def async_update_registration(
        self, vehicle_id: str, registration: str
    ) -> None:
        """Mettre à jour l'immatriculation d'un véhicule."""
        vehicle = self.get_vehicle(vehicle_id)
        if vehicle is None:
            raise HomeAssistantError(f"Véhicule inconnu : {vehicle_id}")
        vehicle["registration"] = registration
        await self.async_save()
        await self.async_refresh()

    async def async_update_tire_pressure(
        self,
        vehicle_id: str,
        tire_pressure_front: Any = None,
        tire_pressure_rear: Any = None,
    ) -> None:
        """Mettre \u00e0 jour les pressions de pneus recommand\u00e9es (AV/AR, bar).

        Seuls les champs fournis sont modifi\u00e9s ; une valeur vide (None/"")
        efface le champ. Plage valide : ]0, 10] bar.
        """
        vehicle = self.get_vehicle(vehicle_id)
        if vehicle is None:
            raise HomeAssistantError(f"V\u00e9hicule inconnu : {vehicle_id}")
        if tire_pressure_front is not None or tire_pressure_front == "":
            vehicle["tire_pressure_front"] = validate_tire_pressure(
                tire_pressure_front, "avant"
            )
        if tire_pressure_rear is not None or tire_pressure_rear == "":
            vehicle["tire_pressure_rear"] = validate_tire_pressure(
                tire_pressure_rear, "arri\u00e8re"
            )
        await self.async_save()
        await self.async_refresh()

    async def async_update_purchase_date(
        self, vehicle_id: str, first_registration_date: str
    ) -> None:
        """Mettre à jour la date de 1ère immatriculation d'un véhicule.

        Le premier point de l'historique du kilométrage (date de mise en
        service, km 0) suit la nouvelle date s'il correspondait à l'ancienne.
        """
        vehicle = self.get_vehicle(vehicle_id)
        if vehicle is None:
            raise HomeAssistantError(f"Véhicule inconnu : {vehicle_id}")
        try:
            datetime.strptime(first_registration_date, "%Y-%m-%d")
        except ValueError as err:
            raise HomeAssistantError(
                f"Date invalide ({first_registration_date}), format attendu : AAAA-MM-JJ"
            ) from err
        old_date = get_first_registration_date(vehicle)
        vehicle[CONF_FIRST_REGISTRATION_DATE] = first_registration_date
        vehicle.pop(CONF_PURCHASE_DATE, None)
        # Suit le point d'amorçage de l'historique du kilométrage
        history: list[dict[str, Any]] = list(vehicle.get("odometer_history") or [])
        if history and history[0].get("km") == 0 and history[0].get("date") == old_date:
            history[0] = {"date": first_registration_date, "km": 0}
            vehicle["odometer_history"] = history
        await self.async_save()
        await self.async_refresh()

    async def async_update_brand_model(
        self,
        vehicle_id: str,
        brand: str,
        model: str,
        model_year: int | None = None,
        photo_base64: str | None = None,
        registration: str | None = None,
        first_registration_date: str | None = None,
        tire_pressure_front: Any = None,
        tire_pressure_rear: Any = None,
    ) -> None:
        """Mettre à jour les informations d'identification d'un véhicule.

        Marque (validée contre brands.json, logo recalculé), modèle,
        année-modèle, photo (base64), immatriculation, date de 1ère
        immatriculation (avec suivi du point d'amorçage de l'historique km)
        et pressions
        de pneus recommandées AV/AR (bar ; valeur vide = efface).

        La marque doit exister dans brands.json ; le logo associé est
        mis à jour automatiquement. Si photo_base64 est fourni, l'image
        est décodée et sauvegardée dans www/pitstop_log/photos/.
        """
        from .const import BRANDS, PHOTOS_DIR, PHOTOS_URL_PREFIX, brand_logo

        vehicle = self.get_vehicle(vehicle_id)
        if vehicle is None:
            raise HomeAssistantError(f"Véhicule inconnu : {vehicle_id}")
        if brand not in BRANDS:
            raise HomeAssistantError(f"Marque inconnue : {brand}")
        vehicle["brand"] = brand
        vehicle["model"] = model
        vehicle["brand_logo"] = brand_logo(brand)
        if model_year is not None:
            vehicle["model_year"] = model_year
        if registration is not None:
            vehicle["registration"] = registration
        if tire_pressure_front is not None or tire_pressure_front == "":
            vehicle["tire_pressure_front"] = validate_tire_pressure(
                tire_pressure_front, "avant"
            )
        if tire_pressure_rear is not None or tire_pressure_rear == "":
            vehicle["tire_pressure_rear"] = validate_tire_pressure(
                tire_pressure_rear, "arrière"
            )
        if first_registration_date:
            try:
                datetime.strptime(first_registration_date, "%Y-%m-%d")
            except ValueError as err:
                raise HomeAssistantError(
                    f"Date invalide ({first_registration_date}), "
                    "format attendu : AAAA-MM-JJ"
                ) from err
            old_date = get_first_registration_date(vehicle)
            vehicle[CONF_FIRST_REGISTRATION_DATE] = first_registration_date
            vehicle.pop(CONF_PURCHASE_DATE, None)
            # Suit le point d'amorçage de l'historique du kilométrage
            history: list[dict[str, Any]] = list(
                vehicle.get("odometer_history") or []
            )
            if (
                history
                and history[0].get("km") == 0
                and history[0].get("date") == old_date
            ):
                history[0] = {"date": first_registration_date, "km": 0}
                vehicle["odometer_history"] = history
        if photo_base64:
            # Retire l'éventuel préfixe data URL (data:image/xxx;base64,)
            payload_b64 = photo_base64
            if payload_b64.startswith("data:"):
                header, _, payload_b64 = payload_b64.partition(",")
            try:
                payload = base64.b64decode(payload_b64)
            except Exception as err:
                raise HomeAssistantError("Image base64 invalide") from err
            # Extension depuis le type MIME du préfixe ou la signature
            ext = ".jpg"
            if header and "image/" in header:
                ext = "." + header.split("image/")[1].split(";")[0]
                if ext == ".jpeg+xml" or ext == ".svg":
                    ext = ".svg" if "svg" in ext else ext
            if payload[:3] == b"\xff\xd8\xff":
                ext = ".jpg"
            elif payload[:8] == b"\x89PNG\r\n\x1a\n":
                ext = ".png"
            elif payload[:4] == b"RIFF" and payload[8:12] == b"WEBP":
                ext = ".webp"
            photos_dir = os.path.join(self.hass.config.path(), PHOTOS_DIR)
            os.makedirs(photos_dir, exist_ok=True)
            target = os.path.join(photos_dir, f"{vehicle_id}{ext}")
            await self.hass.async_add_executor_job(
                _write_file, target, payload
            )
            vehicle["photo"] = f"{PHOTOS_URL_PREFIX}/{vehicle_id}{ext}"
        await self.async_save()
        await self.async_refresh()

    def delete_vehicle(self, vehicle_id: str) -> None:
        """Supprimer un véhicule, ses plans et son historique."""
        self.data["vehicles"].pop(vehicle_id, None)
        self.data["plans"] = {
            pid: plan
            for pid, plan in self.data["plans"].items()
            if plan.get("vehicle_id") != vehicle_id
        }
        self.data["history"] = [
            entry
            for entry in self.data["history"]
            if entry.get("vehicle_id") != vehicle_id
        ]

    async def async_update_odometer(
        self, vehicle_id: str, km: int, entry_date: str | None = None
    ) -> None:
        """Mettre à jour le kilométrage d'un véhicule.

        Sans date (ou date du jour) : met à jour le kilométrage actuel et
        l'historique. Avec une date passée : enregistre/remplace le point de
        l'historique pour cette date sans diminuer le kilométrage actuel
        (sauf si le point devient le plus récent et le plus élevé).
        """
        vehicle = self.get_vehicle(vehicle_id)
        if vehicle is None:
            raise HomeAssistantError(f"Véhicule inconnu : {vehicle_id}")
        if km < 0:
            raise HomeAssistantError("Le kilométrage ne peut pas être négatif")

        today = date.today().isoformat()
        if entry_date and entry_date != today:
            # Point d'historique à une date passée (création ou édition)
            history: list[dict[str, Any]] = list(
                vehicle.get("odometer_history") or []
            )
            history = [
                point for point in history if point.get("date") != entry_date
            ]
            history.append({"date": entry_date, "km": km})
            history.sort(key=lambda point: point.get("date", ""))
            vehicle["odometer_history"] = history
            # Le point devient le plus récent : il définit le kilométrage actuel
            if history[-1]["date"] == entry_date and km > vehicle.get("odometer", 0):
                vehicle["odometer"] = km
                vehicle["odometer_updated_at"] = dt_util.utcnow().isoformat()
        else:
            if km < vehicle.get("odometer", 0):
                raise HomeAssistantError(
                    "Le kilométrage ne peut pas diminuer "
                    f"({km} < {vehicle.get('odometer', 0)})"
                )
            vehicle["odometer"] = km
            vehicle["odometer_updated_at"] = dt_util.utcnow().isoformat()
            self._append_odometer_point(vehicle_id, km)
        await self.async_save()
        await self.async_refresh()

    async def async_delete_odometer_point(
        self, vehicle_id: str, entry_date: str
    ) -> None:
        """Supprimer un point de l'historique du kilométrage."""
        vehicle = self.get_vehicle(vehicle_id)
        if vehicle is None:
            raise HomeAssistantError(f"Véhicule inconnu : {vehicle_id}")
        history: list[dict[str, Any]] = list(
            vehicle.get("odometer_history") or []
        )
        remaining = [
            point for point in history if point.get("date") != entry_date
        ]
        if len(remaining) == len(history):
            raise HomeAssistantError(
                f"Aucun relevé à la date {entry_date}"
            )
        vehicle["odometer_history"] = remaining
        # Si le point supprimé était le plus récent, le kilométrage actuel
        # redevient le maximum des relevés restants
        if history and entry_date >= max(
            point.get("date", "") for point in history
        ):
            max_km = max(
                (point.get("km", 0) for point in remaining), default=0
            )
            vehicle["odometer"] = max_km
            vehicle["odometer_updated_at"] = dt_util.utcnow().isoformat()
        await self.async_save()
        await self.async_refresh()

    # ------------------------------------------------------------------
    # Plans d'entretien (entretiens à faire)
    # ------------------------------------------------------------------
    async def async_add_maintenance_plan(
        self,
        vehicle_id: str,
        name: str,
        interval_km: int | None,
        interval_months: int | None,
        last_km: int | None = None,
        last_date: str | None = None,
    ) -> str:
        """Ajouter une règle d'entretien périodique."""
        vehicle = self.get_vehicle(vehicle_id)
        if vehicle is None:
            raise HomeAssistantError(f"Véhicule inconnu : {vehicle_id}")
        if not interval_km and not interval_months:
            raise HomeAssistantError(
                "Un intervalle en km ou en mois doit être défini"
            )
        plan_id = f"{vehicle_id}_{slugify(name)}"
        if plan_id in self.data["plans"]:
            index = 2
            while f"{plan_id}_{index}" in self.data["plans"]:
                index += 1
            plan_id = f"{plan_id}_{index}"
        self.data["plans"][plan_id] = {
            "vehicle_id": vehicle_id,
            "name": name,
            "interval_km": interval_km,
            "interval_months": interval_months,
            "last_km": last_km,
            "last_date": last_date,
            "active": True,
            "created_at": dt_util.utcnow().isoformat(),
            "created_odometer": vehicle.get("odometer") if vehicle else None,
        }
        await self.async_save()
        await self.async_refresh()
        return plan_id

    async def async_update_maintenance_plan(
        self,
        vehicle_id: str,
        plan_id: str,
        name: str | None = None,
        interval_km: int | None = None,
        interval_months: int | None = None,
    ) -> bool:
        """Mettre à jour une nature d'entretien (nom et/ou intervalles)."""
        vehicle = self.get_vehicle(vehicle_id)
        if vehicle is None:
            raise HomeAssistantError(f"Véhicule inconnu : {vehicle_id}")
        plan = self.data["plans"].get(plan_id)
        if plan is None or plan.get("vehicle_id") != vehicle_id:
            raise HomeAssistantError("Nature d'entretien introuvable")
        new_name = (name if name is not None else plan.get("name") or "").strip()
        if not new_name:
            raise HomeAssistantError("Le nom de la nature ne peut pas être vide")
        new_km = interval_km if interval_km is not None else plan.get("interval_km")
        new_months = (
            interval_months
            if interval_months is not None
            else plan.get("interval_months")
        )
        # 0 efface l'intervalle (normalisé en None)
        new_km = new_km or None
        new_months = new_months or None
        if not new_km and not new_months:
            raise HomeAssistantError(
                "Un intervalle en km ou en mois doit être défini"
            )
        plan["name"] = new_name
        plan["interval_km"] = new_km
        plan["interval_months"] = new_months
        await self.async_save()
        await self.async_refresh()
        return True

    async def async_delete_maintenance_plan(
        self, vehicle_id: str, plan_id: str
    ) -> bool:
        """Supprimer une nature d'entretien (les entrées du carnet sont conservées)."""
        vehicle = self.get_vehicle(vehicle_id)
        if vehicle is None:
            raise HomeAssistantError(f"Véhicule inconnu : {vehicle_id}")
        plan = self.data["plans"].get(plan_id)
        if plan is None or plan.get("vehicle_id") != vehicle_id:
            raise HomeAssistantError("Nature d'entretien introuvable")
        self.delete_plan(plan_id)
        await self.async_save()
        await self.async_refresh()
        return True

    async def async_apply_plan_template(
        self, vehicle_id: str, vehicle_type: str
    ) -> list[str]:
        """Appliquer le gabarit de plans d'un type de v\u00e9hicule."""
        template = plan_template_for_type(vehicle_type)
        return await self.async_apply_plans(vehicle_id, template.get("plans", []))

    async def async_apply_plans(
        self, vehicle_id: str, plans: list[dict[str, Any]]
    ) -> list[str]:
        """Appliquer une liste de plans (gabarit \u00e9ventuellement personnalis\u00e9).

        Les plans dont le nom existe d\u00e9j\u00e0 pour ce v\u00e9hicule ne sont
        pas dupliqu\u00e9s. Retourne la liste des identifiants de plans cr\u00e9\u00e9s.
        """
        vehicle = self.get_vehicle(vehicle_id)
        if vehicle is None:
            raise HomeAssistantError(f"V\u00e9hicule inconnu : {vehicle_id}")
        existing_names = {
            plan.get("name") for _, plan in self.get_plans(vehicle_id)
        }
        created: list[str] = []
        for tpl in plans:
            name = (tpl.get("name") or "").strip()
            interval_km = tpl.get("interval_km")
            interval_months = tpl.get("interval_months")
            if not name or name in existing_names:
                continue
            if not interval_km and not interval_months:
                continue
            base_id = f"{vehicle_id}_{slugify(name)}"
            plan_id = base_id
            index = 2
            while plan_id in self.data["plans"]:
                plan_id = f"{base_id}_{index}"
                index += 1
            self.data["plans"][plan_id] = {
                "vehicle_id": vehicle_id,
                "name": name,
                "interval_km": interval_km,
                "interval_months": interval_months,
                "last_km": None,
                "last_date": None,
                "active": True,
                "created_at": dt_util.utcnow().isoformat(),
            "created_odometer": vehicle.get("odometer") if vehicle else None,
            }
            existing_names.add(name)
            created.append(plan_id)
        if created:
            await self.async_save()
            await self.async_refresh()
        return created

    def get_plans(self, vehicle_id: str) -> list[tuple[str, dict[str, Any]]]:
        """Lister les plans d'entretien actifs d'un véhicule."""
        return [
            (plan_id, plan)
            for plan_id, plan in self.data["plans"].items()
            if plan.get("vehicle_id") == vehicle_id and plan.get("active", True)
        ]

    def set_plan(self, plan_id: str, plan: dict[str, Any]) -> None:
        """Créer ou mettre à jour un plan d'entretien en mémoire."""
        self.data["plans"][plan_id] = plan

    def delete_plan(self, plan_id: str) -> None:
        """Supprimer un plan d'entretien."""
        self.data["plans"].pop(plan_id, None)

    def get_history_entry(self, vehicle_id: str, index: int) -> dict[str, Any] | None:
        """Retourner une entrée d'historique par son index (ordre du menu)."""
        entries = self.get_history(vehicle_id)
        if 0 <= index < len(entries):
            return entries[index]
        return None

    def update_history_entry(
        self, vehicle_id: str, index: int, entry: dict[str, Any]
    ) -> bool:
        """Mettre à jour une entrée d'historique par son index."""
        target = self.get_history_entry(vehicle_id, index)
        if target is None:
            return False
        # Les entrées sont identifiées par leur date + kilométrage + actions
        for pos, stored in enumerate(self.data["history"]):
            if (
                stored.get("vehicle_id") == vehicle_id
                and stored.get("date") == target.get("date")
                and stored.get("km") == target.get("km")
                and stored.get("actions") == target.get("actions")
            ):
                self.data["history"][pos] = entry
                return True
        return False

    def delete_history_entry(self, vehicle_id: str, index: int) -> bool:
        """Supprimer une entrée d'historique par son index."""
        target = self.get_history_entry(vehicle_id, index)
        if target is None:
            return False
        for pos, stored in enumerate(self.data["history"]):
            if (
                stored.get("vehicle_id") == vehicle_id
                and stored.get("date") == target.get("date")
                and stored.get("km") == target.get("km")
                and stored.get("actions") == target.get("actions")
            ):
                del self.data["history"][pos]
                return True
        return False

    # ------------------------------------------------------------------
    # Historique (entretiens faits)
    # ------------------------------------------------------------------
    @staticmethod
    def _normalize_actions(actions: list[str] | str) -> list[str]:
        """Normaliser les natures d'entretien en liste de chaînes."""
        if isinstance(actions, str):
            actions = [actions]
        result: list[str] = []
        for action in actions:
            action = (action or "").strip()
            if action and action not in result:
                result.append(action)
        if not result:
            raise HomeAssistantError(
                "Renseignez au moins une nature d'entretien"
            )
        return result

    async def async_add_maintenance_done(
        self,
        vehicle_id: str,
        date: str,
        km: int,
        actions: list[str] | str,
        cost: float | None = None,
        invoice_url: str | None = None,
        plan_id: str | None = None,
    ) -> None:
        """Enregistrer un entretien réalisé et mettre à jour le kilométrage."""
        actions = self._normalize_actions(actions)
        vehicle = self.get_vehicle(vehicle_id)
        if vehicle is None:
            raise HomeAssistantError(f"Véhicule inconnu : {vehicle_id}")
        try:
            entry_date = datetime.strptime(date, "%Y-%m-%d").date()
        except ValueError as err:
            raise HomeAssistantError(
                "Date invalide, format attendu AAAA-MM-JJ"
            ) from err
        if km < 0:
            raise HomeAssistantError("Le kilométrage ne peut pas être négatif")

        entry = {
            "vehicle_id": vehicle_id,
            "date": entry_date.isoformat(),
            "km": km,
            "actions": actions,
            "cost": cost,
            "invoice_url": invoice_url,
            "created_at": dt_util.utcnow().isoformat(),
        }
        self.data["history"].append(entry)

        # Mise à jour du kilométrage du véhicule si l'intervention est plus récente
        if km > vehicle.get("odometer", 0):
            vehicle["odometer"] = km
            vehicle["odometer_updated_at"] = dt_util.utcnow().isoformat()
        # Le relevé de l'entretien entre dans l'historique du kilométrage
        odo_history = [
            point
            for point in (vehicle.get("odometer_history") or [])
            if point.get("date") != entry_date.isoformat()
        ]
        odo_history.append({
            "date": entry_date.isoformat(),
            "km": km,
            "source": "maintenance",
        })
        odo_history.sort(key=lambda point: point.get("date", ""))
        vehicle["odometer_history"] = odo_history

        # Réinitialisation des plans d'entretien correspondants :
        # tout plan dont le nom figure parmi les natures de l'entretien
        # repart de ce point (km/date). Un plan_id explicite est aussi honoré.
        actions_lower = [a.lower() for a in actions if a]
        for plan_id_, plan in self.data["plans"].items():
            if plan.get("vehicle_id") != vehicle_id:
                continue
            name = (plan.get("name") or "").lower()
            if name and name in actions_lower or plan_id_ == plan_id:
                plan["last_km"] = km
                plan["last_date"] = entry_date.isoformat()

        await self.async_save()
        await self.async_refresh()

    async def async_update_maintenance(
        self,
        vehicle_id: str,
        index: int,
        date: str,
        km: int,
        actions: list[str] | str,
        cost: float | None = None,
        invoice_url: str | None = None,
    ) -> bool:
        """Mettre \u00e0 jour une entr\u00e9e d'historique (entretien r\u00e9alis\u00e9)."""
        actions = self._normalize_actions(actions)
        vehicle = self.get_vehicle(vehicle_id)
        if vehicle is None:
            raise HomeAssistantError(f"V\u00e9hicule inconnu : {vehicle_id}")
        try:
            entry_date = datetime.strptime(date, "%Y-%m-%d").date()
        except ValueError as err:
            raise HomeAssistantError(
                "Date invalide, format attendu AAAA-MM-JJ"
            ) from err
        if km < 0:
            raise HomeAssistantError("Le kilom\u00e9trage ne peut pas \u00eatre n\u00e9gatif")
        target = self.get_history_entry(vehicle_id, index)
        if target is None:
            raise HomeAssistantError("Entr\u00e9e du carnet d'entretien introuvable")
        entry = {
            "vehicle_id": vehicle_id,
            "date": entry_date.isoformat(),
            "km": km,
            "actions": actions,
            "cost": cost,
            "invoice_url": invoice_url or target.get("invoice_url"),
            "created_at": target.get("created_at"),
        }
        if not self.update_history_entry(vehicle_id, index, entry):
            raise HomeAssistantError("Impossible de mettre \u00e0 jour l'entr\u00e9e")
        # Le relevé modifié met à jour l'historique du kilométrage
        vehicle = self.get_vehicle(vehicle_id) or {}
        if km > (vehicle.get("odometer") or 0):
            vehicle["odometer"] = km
            vehicle["odometer_updated_at"] = dt_util.utcnow().isoformat()
        odo_history = [
            point
            for point in (vehicle.get("odometer_history") or [])
            if point.get("date") != entry_date.isoformat()
        ]
        odo_history.append({
            "date": entry_date.isoformat(),
            "km": km,
            "source": "maintenance",
        })
        odo_history.sort(key=lambda point: point.get("date", ""))
        vehicle["odometer_history"] = odo_history
        await self.async_save()
        await self.async_refresh()
        return True

    async def async_delete_maintenance(
        self, vehicle_id: str, index: int
    ) -> bool:
        """Supprimer une entr\u00e9e d'historique (entretien r\u00e9alis\u00e9)."""
        target = self.get_history_entry(vehicle_id, index)
        if not self.delete_history_entry(vehicle_id, index):
            raise HomeAssistantError("Entr\u00e9e du carnet d'entretien introuvable")
        # Retirer aussi le relev\u00e9 kilom\u00e9trique cr\u00e9\u00e9 par cet entretien
        if target is not None:
            vehicle = self.get_vehicle(vehicle_id) or {}
            odo = list(vehicle.get("odometer_history") or [])
            entry_date = target.get("date")
            remaining = [
                point
                for point in odo
                if not (
                    point.get("date") == entry_date
                    and point.get("source") == "maintenance"
                )
            ]
            if len(remaining) != len(odo):
                vehicle["odometer_history"] = remaining
                if odo and entry_date >= max(
                    point.get("date", "") for point in odo
                ):
                    vehicle["odometer"] = max(
                        (point.get("km", 0) for point in remaining),
                        default=0,
                    )
                    vehicle["odometer_updated_at"] = (
                        dt_util.utcnow().isoformat()
                    )
        await self.async_save()
        await self.async_refresh()
        return True

    def get_history(self, vehicle_id: str) -> list[dict[str, Any]]:
        """Retourner l'historique d'un véhicule, du plus récent au plus ancien."""
        entries = [
            entry
            for entry in self.data["history"]
            if entry.get("vehicle_id") == vehicle_id
        ]
        return sorted(entries, key=lambda e: (e.get("date", ""), e.get("km", 0)), reverse=True)

    # ------------------------------------------------------------------
    # Calcul des échéances
    # ------------------------------------------------------------------
    @staticmethod
    def _plan_created_date(plan: dict[str, Any]) -> date | None:
        """Date de création d'un plan (champ created_at), si renseignée."""
        created_at = plan.get("created_at")
        if not created_at:
            return None
        try:
            return datetime.fromisoformat(str(created_at)).date()
        except ValueError:
            return None

    def _backfill_created_odometer(self) -> bool:
        """Renseigner created_odometer des plans créés avant 0.4.2-beta.6.

        Base retenue : le relevé d'historique positif le plus récent avant la
        création du plan, sinon le kilométrage actuel du véhicule. Ainsi le
        « reste (km) » part d'une échéance fixe et diminue quand on roule,
        au lieu d'être recalculé à partir du kilométrage courant à chaque fois.
        """
        plans = self.data.get("plans")
        if not isinstance(plans, dict):
            return False
        changed = False
        for plan in plans.values():
            try:
                if not isinstance(plan, dict):
                    continue
                if (
                    plan.get("created_odometer") is not None
                    or plan.get("last_km") is not None
                ):
                    continue
                vehicle = self.get_vehicle(plan.get("vehicle_id", ""))
                if vehicle is None:
                    continue
                base: int | None = None
                created_day = str(plan.get("created_at") or "")[:10]
                history = vehicle.get("odometer_history")
                if created_day and isinstance(history, list):
                    candidates = [
                        point.get("km") or 0
                        for point in history
                        if isinstance(point, dict)
                        and point.get("date", "") <= created_day
                        and (point.get("km") or 0) > 0
                    ]
                    if candidates:
                        base = max(candidates)
                if base is None:
                    base = _as_int(vehicle.get("odometer")) or 0
                plan["created_odometer"] = base
                changed = True
            except Exception:
                _LOGGER.warning(
                    "Backfill created_odometer ignoré pour un plan",
                    exc_info=True,
                )
        return changed

    def get_due_info(
        self, plan: dict[str, Any], options: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Version robuste de _get_due_info : ne lève jamais d'exception.

        En cas de données illisibles (stockage legacy), retourne un dict sûr
        (« not_urgent », sans échéance) pour ne pas casser les capteurs ni la
        carte Lovelace (boutons d'ajout/édition/suppression).
        """
        try:
            return self._get_due_info(plan, options)
        except Exception:
            _LOGGER.exception(
                "get_due_info: calcul impossible pour la nature %r",
                plan.get("name") if isinstance(plan, dict) else plan,
            )
            return {
                "status": STATUS_NOT_URGENT,
                "due_km": None,
                "due_date": None,
                "km_remaining": None,
                "days_remaining": None,
                "days_total": None,
                "last_km": None,
                "last_date": None,
            }

    def _get_due_info(
        self, plan: dict[str, Any], options: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Calculer l'état d'une nature d'entretien (reminder à 4 statuts).

        Seuils personnalisables via les options du véhicule (étape « Rappels »),
        défauts dans REMINDER_DEFAULTS. « past_due » (échéance dépassée) est
        toujours prioritaire et non paramétrable.
        Retourne le statut, le kilométrage cible, la date cible et le reste
        à faire en km et en jours.
        """
        thresholds = dict(REMINDER_DEFAULTS)
        for key in REMINDER_DEFAULTS:
            value = _as_int((options or {}).get(key))
            if value is not None:
                thresholds[key] = value
        vehicle = self.get_vehicle(plan.get("vehicle_id", ""))
        odometer = (_as_int(vehicle.get("odometer")) or 0) if vehicle else 0
        interval_km = _as_int(plan.get("interval_km"))
        interval_months = _as_int(plan.get("interval_months"))
        last_km = _as_int(plan.get("last_km"))
        last_date_str = plan.get("last_date")

        km_remaining: int | None = None
        due_km: int | None = None
        days_remaining: int | None = None
        days_total: int | None = None
        due_date: date | None = None
        today = dt_util.now().date()

        # Échéance basée sur le kilométrage
        if interval_km:
            base_km = last_km
            if base_km is None:
                base_km = _as_int(plan.get("created_odometer"))
            if base_km is None:
                base_km = odometer
            due_km = base_km + interval_km
            km_remaining = due_km - odometer

        # Échéance basée sur le temps
        if interval_months:
            base_date = None
            if last_date_str:
                try:
                    base_date = datetime.strptime(
                        str(last_date_str), "%Y-%m-%d"
                    ).date()
                except (TypeError, ValueError):
                    base_date = None
            if base_date is None:
                # Sans entretien réalisé : base = création du plan (created_at)
                base_date = self._plan_created_date(plan) or today
            due_date = _add_months(base_date, interval_months)
            days_remaining = (due_date - today).days
            days_total = (due_date - base_date).days

        # Sévérité = max entre la dimension km et la dimension temps
        # 0 = pas urgent, 1 = urgent, 2 = très urgent, 3 = en retard
        level = 0
        if km_remaining is not None:
            if km_remaining <= 0:
                level = 3
            elif km_remaining <= thresholds[CONF_REMINDER_VERY_URGENT_KM]:
                level = max(level, 2)
            elif km_remaining <= thresholds[CONF_REMINDER_URGENT_KM]:
                level = max(level, 1)
        if days_remaining is not None:
            if days_remaining <= 0:
                level = 3
            elif days_remaining <= thresholds[CONF_REMINDER_VERY_URGENT_DAYS]:
                level = max(level, 2)
            elif days_remaining <= thresholds[CONF_REMINDER_URGENT_DAYS]:
                level = max(level, 1)
        status = (
            STATUS_NOT_URGENT,
            STATUS_URGENT,
            STATUS_VERY_URGENT,
            STATUS_PAST_DUE,
        )[level]

        return {
            "status": status,
            "due_km": due_km,
            "due_date": due_date.isoformat() if due_date else None,
            "km_remaining": km_remaining,
            "days_remaining": days_remaining,
            "days_total": days_total,
            "last_km": last_km,
            "last_date": last_date_str,
        }

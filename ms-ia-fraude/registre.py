"""Enregistrement de l’API FastAPI dans le registre Eureka."""

import asyncio
import json
import logging
import os
import socket
from contextlib import asynccontextmanager
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

APP = "MS-IA-FRAUDE"
INTERVALLE = 30
logger = logging.getLogger(__name__)


class ClientEureka:
    def __init__(self, url: str, hote: str, port: int, instance_id: str):
        self.collection = f"{url.rstrip('/')}/apps/{APP}"
        self.instance = f"{self.collection}/{quote(instance_id, safe='')}"
        adresse = f"http://{hote}:{port}"
        self.enregistrement = {
            "instance": {
                "instanceId": instance_id,
                "app": APP,
                "hostName": hote,
                "ipAddr": hote,
                "vipAddress": APP.lower(),
                "status": "UP",
                "port": {"$": port, "@enabled": "true"},
                "securePort": {"$": 443, "@enabled": "false"},
                "homePageUrl": f"{adresse}/",
                "statusPageUrl": f"{adresse}/health",
                "healthCheckUrl": f"{adresse}/health",
                "dataCenterInfo": {
                    "@class": "com.netflix.appinfo.InstanceInfo$DefaultDataCenterInfo",
                    "name": "MyOwn",
                },
                "leaseInfo": {"renewalIntervalInSecs": INTERVALLE, "durationInSecs": 90},
            },
        }

    def requete(self, methode: str, url: str, contenu: dict | None = None) -> int:
        corps = json.dumps(contenu).encode() if contenu is not None else None
        requete = Request(url, data=corps, method=methode, headers={"Content-Type": "application/json"})
        try:
            with urlopen(requete, timeout=3) as reponse:
                return reponse.status
        except HTTPError as erreur:
            erreur.close()
            return erreur.code

    async def maintenir(self, arret: asyncio.Event) -> None:
        enregistre = False
        try:
            while not arret.is_set():
                try:
                    if enregistre:
                        statut = await asyncio.to_thread(self.requete, "PUT", self.instance)
                        enregistre = statut == 200
                        if statut not in (200, 404):
                            logger.warning("Renouvellement Eureka refusé (HTTP %s).", statut)
                    if not enregistre and not arret.is_set():
                        statut = await asyncio.to_thread(self.requete, "POST", self.collection, self.enregistrement)
                        enregistre = statut == 204
                        if not enregistre:
                            logger.warning("Enregistrement Eureka refusé (HTTP %s).", statut)
                except (URLError, OSError):
                    logger.warning("Registre Eureka indisponible. Nouvelle tentative dans %s s.", INTERVALLE)
                try:
                    await asyncio.wait_for(arret.wait(), timeout=INTERVALLE)
                except TimeoutError:
                    pass
        finally:
            try:
                statut = await asyncio.to_thread(self.requete, "DELETE", self.instance)
                if statut not in (200, 404):
                    logger.warning("Désenregistrement Eureka refusé (HTTP %s).", statut)
            except (URLError, OSError):
                logger.warning("Désenregistrement Eureka indisponible.")


@asynccontextmanager
async def cycle_eureka(app):
    url = os.getenv("EUREKA_URL", "").strip()
    if not url:
        yield
        return

    hote = os.getenv("EUREKA_INSTANCE_HOSTNAME") or socket.gethostname()
    port = int(os.getenv("EUREKA_INSTANCE_PORT", "8003"))
    instance_id = os.getenv("EUREKA_INSTANCE_ID") or f"{APP.lower()}:{hote}:{port}"
    client = ClientEureka(url, hote, port, instance_id)
    arret = asyncio.Event()
    tache = asyncio.create_task(client.maintenir(arret))
    try:
        yield
    finally:
        arret.set()
        await tache

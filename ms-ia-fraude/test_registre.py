import json
import os
import unittest
from threading import Event
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

from fastapi.testclient import TestClient

from main import app


class TestRegistre(unittest.TestCase):
    def test_enregistrement_renouvellement_reprise_et_arret(self):
        appels = []
        renouvellement = Event()

        def ouvrir(requete, *, timeout):
            methode = requete.get_method()
            appels.append((methode, requete.full_url, requete.data))
            if methode == "PUT":
                if sum(appel[0] == "PUT" for appel in appels) == 1:
                    raise HTTPError(requete.full_url, 404, "Instance inconnue", {}, None)
                renouvellement.set()
            reponse = MagicMock()
            reponse.__enter__.return_value.status = 204 if methode == "POST" else 200
            return reponse

        url = "http://registre.example.test:8761/eureka/"
        env = {
            "EUREKA_URL": url,
            "EUREKA_INSTANCE_HOSTNAME": "fraude.example.test",
            "EUREKA_INSTANCE_PORT": "18003",
            "EUREKA_INSTANCE_ID": "fraude:instance-1",
        }
        with (
            patch.dict(os.environ, env),
            patch("registre.INTERVALLE", 0.05),
            patch("registre.urlopen", side_effect=ouvrir),
            TestClient(app) as client,
        ):
            self.assertEqual(client.get("/health").status_code, 200)
            self.assertTrue(renouvellement.wait(4))

        self.assertEqual([appel[0] for appel in appels[:4]], ["POST", "PUT", "POST", "PUT"])
        self.assertEqual(appels[-1][:2], ("DELETE", url + "apps/MS-IA-FRAUDE/fraude%3Ainstance-1"))
        _, route, charge = appels[0]
        self.assertEqual(route, url + "apps/MS-IA-FRAUDE")
        instance = json.loads(charge)["instance"]
        self.assertEqual(instance["port"]["$"], 18003)
        self.assertEqual(instance["healthCheckUrl"], "http://fraude.example.test:18003/health")

    def test_demarrage_sans_registre(self):
        with patch.dict(os.environ, {"EUREKA_URL": ""}), patch("registre.ClientEureka") as registre:
            with TestClient(app) as client:
                self.assertEqual(client.get("/health").status_code, 200)
            registre.assert_not_called()

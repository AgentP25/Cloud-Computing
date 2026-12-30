"""Load test for the auto scaling demo: visitors browsing the website.

Run:  locust -f tests/load/locustfile.py --host http://<load-balancer-address>
Only point it at our own load balancer. It never calls the admin pages or OpenDOSM.
"""
import random

from locust import HttpUser, between, task

POPULAR = (1, 1110, 263, 1589, 2066)  # the buttons on the front page


class Visitor(HttpUser):
    wait_time = between(1, 3)  # seconds between actions

    def on_start(self):
        response = self.client.get("/api/states")
        self.states = response.json() if response.ok else []

    @task(2)
    def front_page(self):
        self.client.get("/")

    @task(2)
    def information(self):
        self.client.get("/api/info")
        self.client.get("/api/items")

    @task(4)
    def dashboard(self):
        if not self.states:
            return
        params = {"item": random.choice(POPULAR), "state": random.choice(self.states),
                  "period": random.choice(("3", "6"))}
        with self.client.get("/api/dashboard", params=params, name="/api/dashboard", catch_response=True) as response:
            if response.status_code == 404:  # not every item is sold in every state
                response.success()

    @task(1)
    def search_form(self):
        self.client.get("/api/options")

    @task(2)
    def popular_item(self):
        code = random.choice(POPULAR)
        state = random.choice(self.states) if self.states and random.random() < 0.3 else None
        params = {"state": state} if state else {}
        suffix = "?state" if state else ""  # groups the results, instead of one line per state
        with self.client.get(f"/api/items/{code}", params=params, name="/api/items/[code]" + suffix,
                             catch_response=True) as response:
            # Not every item is sold in every state: that answer is correct, not a failure.
            if state and response.status_code == 404:
                response.success()
        self.client.get(f"/api/items/{code}/trend", params=params, name="/api/items/[code]/trend" + suffix)

    @task(1)
    def health(self):
        self.client.get("/health")

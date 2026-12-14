"""IPv4 vor IPv6 bei den Servern der Anbieter (Issue #52, network.py).

Der Befund vom Laptop des Issue-Erstellers: Das WLAN meldet eine IPv6-Adresse und eine Standardroute, verwirft aber
IPv6-Pakete. generativelanguage.googleapis.com hat acht IPv6-Adressen vor seinen IPv4-Adressen, und
socket.create_connection probiert sie nacheinander durch, jede bis zum Zeitlimit des Sockets, ohne Limit rund 2 Minuten.
Browser und curl weichen nach Happy Eyeballs auf IPv4 aus, die Python-Clients nicht. Geprüft wird die Reihenfolge, die
die App den Clients liefert. Ein Netz braucht das nicht: socket.getaddrinfo ist ersetzt.
"""
import socket

import pytest

from fakes import FakeGemini, install
from helpers import new_app

HOST = "generativelanguage.googleapis.com"


def entry(family, address, port=443):
    """Ein Ergebnis von getaddrinfo, in der Form der Adresse je Familie."""
    sockaddr = (address, port) if family == socket.AF_INET else (address, port, 0, 0)
    return family, socket.SOCK_STREAM, 6, "", sockaddr


V6 = [entry(socket.AF_INET6, f"2001:db8::{i}") for i in range(1, 9)]
V4 = [entry(socket.AF_INET, f"192.0.2.{i}") for i in range(1, 5)]


@pytest.fixture
def resolver(monkeypatch):
    """socket.getaddrinfo liefert wie im Netz des Issues zuerst IPv6 und dann IPv4. Die Liste hält die Aufrufe fest."""
    calls = []

    def getaddrinfo(host, *args, **kwargs):
        calls.append((host, args, kwargs))
        return list(V6 + V4)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    return calls


def test_ipv4_addresses_come_first_and_none_is_dropped(app):
    mixed = [V6[0], V4[0], V6[1], V4[1], V6[2]]
    # stabil: innerhalb der Familien bleibt die Reihenfolge
    assert app.ipv4_first(mixed) == [V4[0], V4[1], V6[0], V6[1], V6[2]]
    assert app.ipv4_first(V6 + V4) == V4 + V6


def test_addresses_without_ipv4_keep_their_order(app):
    """Ein Netz nur mit IPv6 (oder ein Server nur mit IPv6) bleibt, wie es ist: IPv6 ist der Rückfall, nicht
    verboten."""
    assert app.ipv4_first(V6) == V6 and app.ipv4_first([]) == []


@pytest.mark.parametrize("host", [HOST, "www.googleapis.com", "oauth2.googleapis.com", "api.openai.com",
                                  "api.anthropic.com", "API.OpenAI.com", HOST + "."])
def test_the_servers_of_the_providers_get_ipv4_first(app, resolver, host):
    assert app.prefer_ipv4() is True
    assert socket.getaddrinfo(host, 443) == V4 + V6


@pytest.mark.parametrize("host", ["example.com", "localhost", "googleapis.com", "evilgoogleapis.com",
                                  "googleapis.com.evil.test", "openai.com.example.org", "", None, b"api.openai.com"])
def test_every_other_host_stays_untouched(app, resolver, host):
    app.prefer_ipv4()
    assert socket.getaddrinfo(host, 443) == V6 + V4  # None: so fragt ein lauschender Server (Streamlit selbst)


def test_arguments_and_results_pass_through(app, resolver):
    app.prefer_ipv4()
    socket.getaddrinfo(HOST, 443, 0, socket.SOCK_STREAM)
    socket.getaddrinfo(HOST, port=80, family=socket.AF_UNSPEC)
    assert resolver == [(HOST, (443, 0, socket.SOCK_STREAM), {}), (HOST, (), {"port": 80, "family": socket.AF_UNSPEC})]


def test_prefer_ipv4_installs_itself_only_once(app, resolver):
    assert app.prefer_ipv4() is True
    installed = socket.getaddrinfo
    assert app.prefer_ipv4() is False and app.prefer_ipv4() is False  # das Hauptskript ruft es bei jedem Rerun auf
    assert socket.getaddrinfo is installed
    socket.getaddrinfo(HOST, 443)
    assert len(resolver) == 1  # nicht doppelt eingehängt: Das Original wurde einmal gefragt


def test_an_empty_list_switches_it_off(app, resolver, monkeypatch):
    fake = socket.getaddrinfo
    monkeypatch.setattr(app.modules["network"], "IPV4_FIRST_HOSTS", ())
    assert app.prefer_ipv4() is False
    assert socket.getaddrinfo is fake and fake(HOST, 443) == V6 + V4


def test_the_list_decides_which_servers_count(app, resolver, monkeypatch):
    monkeypatch.setattr(app.modules["network"], "IPV4_FIRST_HOSTS", (".example.org",))
    app.prefer_ipv4()
    assert socket.getaddrinfo("www.example.org", 443) == V4 + V6
    assert socket.getaddrinfo(HOST, 443) == V6 + V4


def test_the_default_list_names_the_three_providers_and_google_drive(app):
    hosts = app.IPV4_FIRST_HOSTS
    assert all(host.startswith(".") for host in hosts)  # mit Punkt: „evilgoogleapis.com“ gehört nicht dazu
    for server in (HOST, "www.googleapis.com", "api.openai.com", "api.anthropic.com"):
        assert server.endswith(tuple(hosts)), server


@pytest.mark.ui
def test_the_main_script_installs_it_and_logs_that_once(monkeypatch, home):
    install(monkeypatch, FakeGemini())
    at = new_app()
    at.run()
    at.run()
    assert not at.exception and hasattr(socket.getaddrinfo, "aibui_original")
    text = (home / "data" / "logs" / "ai-batch-ui.log").read_text("utf-8")
    assert text.count("versucht die App IPv4 vor IPv6") == 1  # beim zweiten Rerun steht sie schon

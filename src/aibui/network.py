"""Netzwerk (Issue #52): Zu den Servern der Anbieter versucht die App IPv4 vor IPv6. Kein Streamlit-Aufruf in diesem Modul.

Warum: Browser und curl verbinden sich nach „Happy Eyeballs“ (RFC 8305), sie probieren IPv4 und IPv6 fast gleichzeitig. Die
Python-Clients tun das nicht. httpx, requests und httplib2 rufen socket.create_connection() auf, und das probiert die
Adressen eines Servers nacheinander durch, in der Reihenfolge, die das Betriebssystem liefert, und wartet bei jeder bis zu
deren Zeitlimit. Meldet ein Netz eine IPv6-Adresse und eine Standardroute, verwirft aber die IPv6-Pakete, kommt IPv6 zuerst
und jede Adresse kostet das volle Limit: generativelanguage.googleapis.com hat acht IPv6-Adressen vor seinen IPv4-Adressen.
Ohne Zeitlimit (so ist das Gemini-SDK) sind das rund 2 Minuten je Adresse, der Start hängt bei „Lade Datei … hoch“, während
der Browser desselben Rechners alles erreicht.

Darum stellt prefer_ipv4() die IPv4-Adressen der Server aus IPV4_FIRST_HOSTS vor die IPv6-Adressen. IPv6 bleibt als Rückfall:
Gibt es zu einem Server keine IPv4-Adresse (Netz nur mit IPv6), ändert sich nichts. Andere Server und alles, was die App
sonst tut, bleiben unberührt.
"""
import logging
import socket

from .config import IPV4_FIRST_HOSTS

log = logging.getLogger(__name__)


def ipv4_first(results):
    """Die Ergebnisse von getaddrinfo mit allen IPv4-Adressen vorn. Die Reihenfolge innerhalb von IPv4 und innerhalb des
    Rests bleibt, und nichts fällt weg: sorted() ist stabil."""
    return sorted(results, key=lambda result: result[0] != socket.AF_INET)


def is_listed(host):
    """Gehört der Rechnername zu einem Server aus IPV4_FIRST_HOSTS (Endung, ohne Groß/Klein und ohne den Punkt am Ende)?
    None (so fragt ein lauschender Server) und Bytes sind nie dabei."""
    return isinstance(host, str) and host.lower().rstrip(".").endswith(tuple(IPV4_FIRST_HOSTS))


def prefer_ipv4():
    """Ersetzt socket.getaddrinfo durch eine Fassung, die bei Servern aus IPV4_FIRST_HOSTS IPv4 voranstellt. Das Hauptskript
    ruft das bei jedem Rerun auf: Ist die Fassung schon eingebaut, passiert nichts, und bei einer leeren Liste wird nichts
    eingebaut. Gibt True zurück, wenn sie eben erst eingebaut wurde. Alles, was socket.create_connection() benutzt (httpx,
    requests, httplib2), geht durch diese Funktion."""
    original = socket.getaddrinfo
    if not IPV4_FIRST_HOSTS or hasattr(original, "aibui_original"):
        return False

    def getaddrinfo(host, *args, **kwargs):
        results = original(host, *args, **kwargs)
        return ipv4_first(results) if is_listed(host) else results

    getaddrinfo.aibui_original = original  # woran der nächste Aufruf erkennt, dass sie schon steht
    socket.getaddrinfo = getaddrinfo
    log.info("Zu den Servern %s versucht die App IPv4 vor IPv6 (Liste IPV4_FIRST_HOSTS in config.py).",
             ", ".join("*" + host for host in IPV4_FIRST_HOSTS))
    return True

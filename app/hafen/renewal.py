"""Renew a provider-issued HTTP lease using the original hoster link."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from urllib.parse import urlsplit

from app.hafen.accounts import Accounts
from app.hafen.providers import DDownload, GOFILE, GoFile, LinkSnappy, ProviderError, gofileCode
from app.models.task import RemoteFile, ResourceTaskOptions, TaskError
from app.platform.filesystem import toSafeFilename


EXPIRED_STATUS = {401, 403, 404, 410}


def entity_origin(url):
    p = urlsplit(url)
    return f"{p.scheme.lower()}://{p.hostname}:{p.port or (443 if p.scheme.lower() == 'https' else 80)}"


def strong_tag(tag):
    return bool(tag and len(tag) > 2 and tag.startswith('"') and tag.endswith('"'))


def validate_replacement(old, new, partial):
    if old.fileSize > 0 and new.fileSize != old.fileSize:
        raise TaskError("Die Ersatzdatei hat eine andere Größe. Vorhandene Daten bleiben erhalten.")
    if partial and not (
        new.canUseRangeRequests and old.fileSize > 0 and old.entityOrigin
        and new.entityOrigin == old.entityOrigin and strong_tag(old.entityTag) and new.entityTag == old.entityTag
    ):
        raise TaskError("Die Identität der Ersatzdatei ist nicht bestätigt. Der Teildownload bleibt erhalten.")


def resolve_saved(provider, source, filename=""):
    if provider not in {"DDownload", "LinkSnappy", GOFILE}:
        raise TaskError("Unbekanntes Downloadkonto.")
    try:
        user, secret = Accounts().load(provider)
    except Exception:
        raise TaskError("Der Zugangsspeicher konnte nicht geöffnet werden.") from None
    if not secret:
        if provider == GOFILE:
            raise TaskError("Bitte den GoFile-Premium-API-Token unter Konten hinterlegen.")
        raise TaskError("Bitte das Downloadkonto im Link-Eingang hinterlegen.")
    try:
        if provider == GOFILE:
            return GoFile(secret).resolve(source, filename)
        account = DDownload(secret) if provider == "DDownload" else LinkSnappy(user, secret)
        return account.resolve(source)
    except ProviderError as exc:
        raise TaskError(str(exc)) from None


async def probe_transfer(options):
    from http_pack.pack import probe
    try:
        return await probe(options)
    except TaskError:
        raise
    except Exception:
        raise TaskError("Der Downloadserver konnte die Datei nicht bestätigen.") from None


async def parse_provider_task(options):
    from http_pack.pack import buildTask
    transfer = replace(options, url=options.transferUrl, transferUrl="")
    try:
        file = await probe_transfer(transfer)
    except TaskError as exc:
        if exc.params.get("status") not in EXPIRED_STATUS:
            raise
        url = await asyncio.to_thread(resolve_saved, options.providerName, options.url)
        transfer = replace(transfer, url=url)
        file = await probe_transfer(transfer)
    task = buildTask(replace(transfer, file=file))
    task.url = options.url
    task.providerName = options.providerName
    return task


def build_gofile_task(options):
    from http_pack.pack import buildTask

    code = gofileCode(options.url)
    if not code:
        raise TaskError("Dieser Link ist keine unterstützte GoFile-Freigabe.")
    sourceName = options.name.strip() if isinstance(options, ResourceTaskOptions) else ""
    if sourceName.casefold() in {code.casefold(), f"{code.casefold()}.html", "n.a", "n.a.", "n/a"}:
        sourceName = ""
    fallback = f"GoFile-{code}"
    name = toSafeFilename(sourceName, fallback=fallback) if sourceName else fallback
    prepared = replace(options, file=RemoteFile(name, 0, False), providerName=GOFILE, shouldRequireFile=True)
    if isinstance(prepared, ResourceTaskOptions):
        prepared = replace(prepared, name=name)
    task = buildTask(prepared)
    task.providerName = GOFILE
    task.providerFileName = sourceName
    task.steps[0].url = ""
    return task

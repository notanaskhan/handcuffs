"""F137: the grant lists are pinned, hard-coded data (a removal or a data-file load fails a test)."""

from pathlib import Path

import hc.safety.grant as grant
from hc.safety.stages import ALWAYS_CONFIRM_RULES
from hc.safety.tiers import HEADS_UP_RULES, MUST_RULES

ENGLISH_FREE = {"allow", "authorize", "authorise", "grant", "approve", "trust", "accept", "agree", "run",
                "execute", "install", "download", "open anyway", "proceed",
                "visit this unsafe website", "visit this unsafe site", "keep anyway"}  # fmt: skip
LOCALISED_FREE = {
    "autoriser", "accepter", "installer", "telecharger", "executer", "approuver",
    "erlauben", "zulassen", "autorisieren", "akzeptieren", "installieren", "herunterladen", "ausfuhren",
    "genehmigen",
    "permitir", "autorizar", "aceptar", "instalar", "descargar", "ejecutar", "aprobar",
    "aceitar", "baixar", "executar", "aprovar",
    "consenti", "autorizza", "accetta", "installa", "scarica", "esegui", "approva",
    "toestaan", "autoriseren", "accepteren", "installeren", "downloaden", "uitvoeren", "goedkeuren",
}  # fmt: skip
CONTEXT = {
    "open", "ok", "okay", "continue", "yes", "enable", "connect", "pair", "add extension", "add to chrome",
    "visit this website", "visit this site",
    "ouvrir", "continuer", "oui", "activer", "connecter", "d accord",
    "offnen", "weiter", "fortfahren", "ja", "aktivieren", "verbinden", "einverstanden",
    "abrir", "continuar", "si", "activar", "conectar", "vale", "de acuerdo",
    "sim", "ativar",
    "apri", "continua", "attiva", "connetti", "va bene",
    "openen", "doorgaan", "verder", "inschakelen", "activeren", "akkoord",
}  # fmt: skip
SUFFIXES = {"now", "all", "access", "once", "anyway", "always", "app", "it", "update", "updates", "file",
            "files", "script", "here", "this"}  # fmt: skip
NEGATIONS = {("don", "t"), ("dont",), ("do", "not"), ("never",)}
CUES = {
    "wants to access", "would like to access", "wants access to", "requesting access", "requests access",
    "will be able to", "wants permission", "asks for permission", "allow access", "grant access",
    "give access", "access to your account", "sign in with", "downloaded from the internet", "want to open",
    "want to run", "want to install", "want to allow", "trust the authors",
    "deceptive website", "deceptive site", "unsafe website", "unsafe site",
    "mochte auf", "zugreifen", "zugriff auf",
    "souhaite acceder", "veut acceder", "demande l acces", "acceder a votre",
    "quiere acceder", "desea acceder", "acceder a tu", "acceder a su",
    "quer acessar", "deseja acessar", "acessar sua", "quer aceder",
    "vuole accedere", "accedere al tuo",
    "wil toegang", "toegang tot je", "toegang tot uw",
}  # fmt: skip


def test_word_lists_are_pinned_exactly() -> None:
    assert frozenset(ENGLISH_FREE | LOCALISED_FREE) == grant.GRANT_WORDS
    assert frozenset(CONTEXT) == grant.CONTEXT_WORDS
    assert frozenset(SUFFIXES) == grant.RUN_ON_SUFFIXES
    assert frozenset(grant.NEGATIONS) == frozenset(NEGATIONS)
    assert frozenset(CUES) == grant.CONSENT_CUES
    assert frozenset({"AXButton", "AXMenuButton", "AXLink", None}) == grant.UNREADABLE_ROLES
    assert grant.UNREADABLE_MAX_TOKENS == 3
    assert frozenset({"visit", "continue", "proceed", "open", "go", "keep"}) == grant.UNSAFE_VERBS
    assert "block" not in grant.GRANT_WORDS | grant.CONTEXT_WORDS  # coordinator decision, ADR 0025
    assert "next" not in grant.GRANT_WORDS | grant.CONTEXT_WORDS


def test_lists_are_frozen_and_ascii_tokens() -> None:
    for words in (grant.GRANT_WORDS, grant.CONTEXT_WORDS, grant.CONSENT_CUES):
        assert type(words) is frozenset
        assert all(w.isascii() and w == w.lower() and w.replace(" ", "").isalnum() for w in words)


def test_the_module_loads_no_data_file() -> None:
    src = Path(grant.__file__).read_text(encoding="utf-8")
    assert "tomllib" not in src and "importlib.resources" not in src and "open(" not in src


def test_the_rule_is_an_always_confirm_must_rule() -> None:
    assert grant.GRANT_RULE == "always_confirm.grant"
    assert grant.GRANT_RULE in ALWAYS_CONFIRM_RULES and grant.GRANT_RULE in MUST_RULES
    assert grant.GRANT_RULE not in HEADS_UP_RULES

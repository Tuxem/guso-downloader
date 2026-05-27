"""
Téléchargeur automatique de déclarations GUSO (PDF)
====================================================
Prérequis (hôte) :
    pip install playwright
    playwright install chromium

Usage :
    # Mode interactif — navigateur visible, connexion manuelle
    python guso_downloader.py

    # Mode Docker — headless, session déjà présente dans ./guso_session
    python guso_downloader.py --docker
    python guso_downloader.py --docker --date-debut 01/01/2020 --date-fin 31/12/2025

Les fichiers déjà présents dans ./telechargements_guso/ sont ignorés
(reprise transparente après interruption).
"""

import argparse
import asyncio
import random
import re
import sys
from datetime import date
from pathlib import Path

from playwright.async_api import async_playwright, Page, BrowserContext, Download

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

DOWNLOAD_DIR = Path("./telechargements_guso")
SESSION_DIR = "./guso_session"
SEARCH_URL = "https://www.guso.fr/webguso/commun/recherche/declarations"

DELAY_BETWEEN_ACTIONS = (1.0, 2.5)
DELAY_AFTER_NAVIGATION = (1.5, 3.0)
DELAY_AFTER_BACK = (1.0, 2.0)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Télécharge toutes vos déclarations GUSO au format PDF.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Exemples :\n"
            "  python guso_downloader.py\n"
            "  python guso_downloader.py --docker\n"
            "  python guso_downloader.py --docker --date-debut 01/01/2020 --date-fin 31/12/2025\n"
        ),
    )
    parser.add_argument(
        "--docker",
        action="store_true",
        help="Mode headless : session pré-existante, soumission automatique du formulaire.",
    )
    parser.add_argument(
        "--date-debut",
        default="01/01/2000",
        metavar="DD/MM/YYYY",
        help="Date de début de la période (défaut : 01/01/2000).",
    )
    parser.add_argument(
        "--date-fin",
        default=date.today().strftime("%d/%m/%Y"),
        metavar="DD/MM/YYYY",
        help="Date de fin de la période (défaut : aujourd'hui).",
    )
    return parser.parse_args()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def pause(min_s: float = None, max_s: float = None) -> None:
    lo, hi = (min_s, max_s) if min_s is not None else DELAY_BETWEEN_ACTIONS
    await asyncio.sleep(random.uniform(lo, hi))


async def wait_for_results_table(page: Page, timeout: int = 30_000) -> None:
    """Attend que le tableau des résultats soit chargé et visible."""
    await page.wait_for_selector(
        'a[title^="Visualiser la déclaration"]',
        state="visible",
        timeout=timeout,
    )


async def get_declaration_number_from_detail(page: Page) -> str | None:
    """Lit le numéro de déclaration depuis <p class="decla_nb"><strong>…</strong></p>."""
    locator = page.locator("p.decla_nb strong")
    if await locator.count() > 0:
        text = (await locator.first.inner_text()).strip()
        return re.sub(r"\D", "", text) or text
    return None


async def download_pdf(page: Page, decl_number: str) -> bool:
    """
    Clique sur « Imprimer le feuillet » et enregistre le PDF.
    Retourne True si réussi (ou déjà présent), False sinon.
    """
    dest = DOWNLOAD_DIR / f"guso_{decl_number}.pdf"

    if dest.exists():
        print(f"    → déjà présent, ignoré : {dest.name}")
        return True

    print_btn = page.locator('a[title^="Imprimer le feuillet"]')

    try:
        await print_btn.wait_for(state="visible", timeout=15_000)
    except Exception:
        print(f"    ✗ Bouton « Imprimer le feuillet » introuvable pour {decl_number}")
        return False

    try:
        async with page.expect_download(timeout=60_000) as dl_info:
            await print_btn.click()
        download: Download = await dl_info.value
        await download.save_as(str(dest))
        print(f"    ✓ {dest.name}")
        return True
    except Exception as exc:
        print(f"    ✗ Erreur téléchargement {decl_number} : {exc}")
        try:
            dl = await dl_info.value
            await dl.cancel()
        except Exception:
            pass
        return False


async def go_back_to_results(page: Page) -> None:
    """
    Utilise le bouton « Retour » de la page de détail (porteur du jeton Tapestry)
    plutôt que page.go_back(), pour contourner le noBack() JS du site.
    """
    retour = page.locator("a.back_btn")
    if await retour.count() > 0:
        await retour.first.click()
    else:
        retour_any = page.locator('a[title="Retour à la page précédente"]')
        if await retour_any.count() > 0:
            await retour_any.first.click()
        else:
            await page.go_back()

    await pause(*DELAY_AFTER_BACK)
    await wait_for_results_table(page)


async def process_current_page(page: Page) -> int:
    """
    Traite toutes les déclarations de la page courante.
    Retourne le nombre de déclarations traitées.
    """
    await wait_for_results_table(page)

    count = await page.locator('a[title^="Visualiser la déclaration"]').count()
    print(f"  {count} déclaration(s) sur cette page.")

    for i in range(count):
        links = page.locator('a[title^="Visualiser la déclaration"]')
        link = links.nth(i)

        try:
            link_text = (await link.inner_text()).strip()
            decl_number_fallback = re.sub(r"\D", "", link_text) or f"inconnu_{i+1}"
        except Exception:
            decl_number_fallback = f"inconnu_{i+1}"

        print(f"\n  [{i + 1}/{count}] Déclaration {decl_number_fallback}…")

        try:
            await pause(*DELAY_BETWEEN_ACTIONS)

            await link.click()
            await page.wait_for_load_state("domcontentloaded")
            await pause(0.5, 1.5)

            decl_number = await get_declaration_number_from_detail(page)
            if not decl_number:
                decl_number = decl_number_fallback
                print(f"    ⚠ Numéro non trouvé sur la page de détail, utilise : {decl_number}")

            await pause(*DELAY_BETWEEN_ACTIONS)
            await download_pdf(page, decl_number)

            await pause(*DELAY_BETWEEN_ACTIONS)
            await go_back_to_results(page)

        except Exception as exc:
            print(f"  ✗ Erreur inattendue sur la déclaration {i + 1} : {exc}")
            try:
                await go_back_to_results(page)
            except Exception:
                try:
                    await page.go_back()
                    await wait_for_results_table(page)
                except Exception:
                    print("  ✗ Impossible de revenir au tableau — arrêt de la page.")
                    return i

    return count


async def click_next_page(page: Page) -> bool:
    """
    Cherche et clique sur le bouton de page suivante.
    Retourne True si une page suivante existait, False sinon.
    """
    candidates = [
        'li.t-nav-next a',
        'a:has-text("Suivant")',
        'a[title*="page suivante"]',
        'a[title*="suivante"]',
        'a[title*="Suivant"]',
        'a:has-text("›")',
        'a:has-text(">")',
        'a:has-text(">>")',
    ]

    for selector in candidates:
        locator = page.locator(selector)
        if await locator.count() > 0 and await locator.first.is_visible():
            await locator.first.click()
            try:
                await pause(*DELAY_AFTER_NAVIGATION)
                await wait_for_results_table(page, timeout=20_000)
                return True
            except Exception:
                return False

    return False


# ---------------------------------------------------------------------------
# Mode Docker : soumission automatique du formulaire de recherche
# ---------------------------------------------------------------------------

async def auto_search(page: Page, date_debut: str, date_fin: str) -> None:
    """
    Navigue vers la page de recherche, remplit les dates et soumet le formulaire.
    Lève une RuntimeError si la session est expirée ou si les résultats n'apparaissent pas.
    """
    print(f"  Navigation vers : {SEARCH_URL}")
    await page.goto(SEARCH_URL)
    await page.wait_for_load_state("domcontentloaded")
    await pause(1.0, 2.0)

    # Détection de session expirée : le formulaire de recherche doit être présent
    if not await page.locator("#formRechercheDeclarations").is_visible():
        raise RuntimeError(
            "Formulaire de recherche introuvable. La session est probablement expirée.\n"
            "  → Lancez d'abord le script en mode normal (sans --docker) pour vous reconnecter,\n"
            "    puis relancez en mode --docker."
        )

    # Remplissage des champs de date (clear + fill pour écraser les valeurs pré-remplies)
    print(f"  Période : {date_debut} → {date_fin}")
    await page.fill("#datepickerDateDebut", date_debut)
    await page.fill("#datepickerDateFin", date_fin)
    await pause(0.5, 1.0)

    # Le bouton est initialement caché (display:none) puis affiché par le JS Tapestry
    submit_btn = page.locator("#boutonRechercher")
    await submit_btn.wait_for(state="visible", timeout=10_000)
    await submit_btn.click()

    print("  Attente des résultats…")
    try:
        await wait_for_results_table(page, timeout=30_000)
    except Exception:
        raise RuntimeError(
            "Aucun résultat trouvé pour cette période. "
            "Vérifiez les dates ou votre connexion."
        )


# ---------------------------------------------------------------------------
# Point d'entrée principal
# ---------------------------------------------------------------------------

async def main(args: argparse.Namespace) -> None:
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

    async with async_playwright() as p:
        context: BrowserContext = await p.chromium.launch_persistent_context(
            user_data_dir=SESSION_DIR,
            headless=args.docker,
            accept_downloads=True,
            downloads_path=str(DOWNLOAD_DIR),
            viewport={"width": 1280, "height": 900},
        )

        page: Page = context.pages[0] if context.pages else await context.new_page()

        print("=" * 60)
        print("  Téléchargeur GUSO — Déclarations salarié (PDF)")
        if args.docker:
            print("  Mode : Docker (headless)")
        else:
            print("  Mode : Interactif")
        print("=" * 60)

        if args.docker:
            # ── Mode Docker : soumission automatique ─────────────────────────
            try:
                await auto_search(page, args.date_debut, args.date_fin)
            except RuntimeError as exc:
                print(f"\n✗ {exc}")
                await context.close()
                sys.exit(1)

        else:
            # ── Mode interactif : connexion et recherche manuelles ────────────
            print(f"\nOuverture de : {SEARCH_URL}")
            await page.goto(SEARCH_URL)

            print(
                "\n>>> ACTION REQUISE :\n"
                "    1. Connectez-vous si nécessaire (France Travail Connect).\n"
                "    2. Saisissez vos critères de recherche (dates, etc.).\n"
                "    3. Cliquez sur « Rechercher ».\n"
                "    4. Attendez d'être sur la page avec le TABLEAU des résultats.\n"
            )
            input(">>> Appuyez sur ENTRÉE pour démarrer le téléchargement… ")

            try:
                await wait_for_results_table(page, timeout=10_000)
            except Exception:
                print(
                    "\n⚠ Aucun lien de déclaration trouvé. "
                    "Assurez-vous d'être sur la page de résultats et relancez."
                )
                await context.close()
                return

        print("\nTableau de résultats détecté. Démarrage…")

        # ── Boucle sur toutes les pages de résultats ─────────────────────────
        page_num = 1
        total_processed = 0

        while True:
            print(f"\n{'─' * 40}")
            print(f"  Page de résultats n°{page_num}")
            print(f"{'─' * 40}")

            processed = await process_current_page(page)
            total_processed += processed

            await pause(*DELAY_AFTER_NAVIGATION)

            has_next = await click_next_page(page)
            if not has_next:
                print("\n  Aucune page suivante — fin du traitement.")
                break

            page_num += 1

        # ── Fin ───────────────────────────────────────────────────────────────
        print("\n" + "=" * 60)
        print(f"  Terminé ! {total_processed} déclaration(s) traitée(s).")
        print(f"  PDFs enregistrés dans : {DOWNLOAD_DIR.resolve()}")
        print("=" * 60)

        if not args.docker:
            input("\nAppuyez sur ENTRÉE pour fermer le navigateur… ")

        await context.close()


if __name__ == "__main__":
    asyncio.run(main(parse_args()))

---
name: "pyrevit-button-builder"
description: "Créer, corriger ou organiser des boutons pyRevit (pushbuttons) dans l'extension Revit d'ayoub — générateurs de familles, outils projet, scripts Revit API. Utiliser dès que l'utilisateur demande « créer un bouton », un script pyRevit, une famille générée par code, ou une automatisation Revit, même sans mentionner pyRevit explicitement."
---

# pyRevit Button Builder

Créer des boutons pyRevit fiables pour Revit 2026 dans l'extension personnelle d'ayoub, en évitant les pièges d'API déjà rencontrés et corrigés.

## Environnement

- Revit 2026.4 (français), pyRevit 6.4, moteur **IronPython 2.7** — pas de f-strings, utiliser `.format()`. Écrire le code et les chaînes en ASCII (sans accents) pour éviter les soucis d'encodage ; les accents sont OK dans les commentaires si le fichier commence par `# -*- coding: utf-8 -*-`.
- Extension : `C:\Users\UNITEDBIM\AppData\Roaming\pyRevit\Extensions\CircularReservation.extension\UNITEDBIM.tab\Families.panel\`
- Le panneau est organisé en menus déroulants. Créer chaque nouveau bouton DANS le bon menu :
  - `Creer Famille.pulldown\` → générateurs de familles (équipements, réservations, luminaires…)
  - `Outils Famille.pulldown\` → modification de familles existantes (paramètres, couleurs, supports…)
  - `Outils Projet.pulldown\` → outils projet (filtres, vues, transferts, systèmes…)
- Un bouton = un dossier `Nom Du Bouton.pushbutton\` contenant `script.py` et `bundle.yaml` :
  ```yaml
  title: "Ligne1\nLigne2"
  tooltip: >
    Description courte.
  author: ayoub
  ```
- Après chaque création/modification : demander à l'utilisateur **pyRevit → Reload**. Le contenu des menus ne se met à jour qu'au Reload ; en cas d'absence persistante, redémarrer Revit (cache).
- Des anciens boutons à la racine du panneau sont masqués via `__beta__ = True` dans leur script (pyRevit ne charge pas les scripts beta tant que « Load beta tools » est décoché). Ne pas retirer ces marqueurs. Certains scripts des pulldowns sont des relais qui `exec` un script d'origine à la racine — si on modifie un outil existant, chercher d'abord le script canonique.
- Erreurs : l'utilisateur envoie des captures du traceback pyRevit. Lire la ligne + l'exception, corriger, redemander Reload.
- MCP Revit (BIMBridge, outils `mcp__Revit__*`) : s'il est connecté, l'utiliser pour inspecter le modèle ouvert (sélection, paramètres, familles) AVANT d'écrire un script — mais les actions (transactions, édition de familles) passent par les boutons pyRevit.

## Squelette standard d'un script

```python
# -*- coding: utf-8 -*-
"""Docstring: ce que fait le bouton, mode d'emploi."""

__title__ = "Nom\nBouton"
__author__ = "ayoub"

from pyrevit import revit, forms, script
from Autodesk.Revit.DB import (...)

doc = revit.doc
uidoc = revit.uidoc
app = doc.Application
output = script.get_output()

def mm(v):
    return v / 304.8   # mm -> pieds internes

def main():
    ...

if __name__ == "__main__":
    main()
```

Dialogues : `forms.ask_for_string(default=..., prompt=..., title=...)` pour les valeurs (format `L,l,H` à parser), `forms.SelectFromList.show(items, multiselect=...)` pour les choix, `forms.alert(msg, yes=True, no=True)` pour confirmer, `forms.alert(..., exitscript=True)` pour abandonner proprement.

## Pièges API Revit 2026 (tous rencontrés et vérifiés)

1. `ElementId.Value` — `IntegerValue` a été supprimé en 2026.
2. **FamilyManager** : créer un type (`fm.NewType("Standard")`) AVANT `fm.Set(...)` ou `fm.SetFormula(...)`, sinon « There is no valid family type ».
3. Une formule d'un paramètre **type** ne peut pas référencer un paramètre **instance** — garder la même nature des deux côtés.
4. `FamilyCreate.NewDimension` exige une vue dont le plan contient la direction mesurée : choisir l'élévation de face (`abs(v.ViewDirection.Y) > 0.9`), pas la première élévation trouvée.
5. Longueur réglable par instance : associer `EXTRUSION_END_PARAM` de l'extrusion à un paramètre famille via `fm.AssociateElementParameterToFamilyParameter(pend, fp)` — c'est le mécanisme pour rails/supports/suspensions qui suivent une hauteur.
6. Après `fam_doc.LoadFamily(doc, opts)`, l'ancienne référence `Family` du projet est invalide — mettre en cache `family.Name` AVANT le chargement.
7. Toujours fermer les documents famille dans un `finally: fam_doc.Close(False)`.
8. Chargement avec écrasement : classe `IFamilyLoadOptions` avec `overwriteParameterValues.Value = True; return True` dans les deux méthodes.
9. Choix du gabarit `.rft` : scanner `app.FamilyTemplatePath` + `C:\ProgramData\Autodesk\RVT 2026\Family Templates\French` (puis English). Normaliser les accents (`é/è → e`), **exclure** les variantes « basé sur … » (mur, plafond, sol, face, ligne, deux niveaux — `NewExtrusion` y est parfois interdit) et préférer le nom le plus court contenant « generique metrique ». Exception : pour les réservations perçantes, prendre exprès le gabarit « basé sur une face ».
10. Vides : `NewExtrusion(False, ...)` + paramètre famille `FAMILY_ALLOW_CUT_WITH_VOIDS` mis à 1 pour couper l'hôte dans le projet.
11. Sélection : `uidoc.Selection.GetElementIds()` puis fallback `uidoc.Selection.PickObject(ObjectType.Element, msg)` — `revit.pick_element` est peu fiable. Placement en série : `uidoc.PromptForFamilyInstancePlacement(symbol)` (activer le symbole dans une transaction avant, attraper l'exception d'annulation).
12. Matériaux : `Material.Create(doc, nom)` → `m.Color = Color(r,g,b)`, `m.UseRenderAppearanceForShading = False`, `m.Transparency = 0-100`. La transparence est invisible si « Graphique accéléré » est actif ou en style filaire — le préciser à l'utilisateur.
13. Copie entre documents : `ElementTransformUtils.CopyElements(src, ids, doc, Transform.Identity, opts)` avec `IDuplicateTypeNamesHandler` retournant `UseDestinationTypes`. **Filtrer** les éléments non copiables : `PipingSystem`/`MechanicalSystem`, éléments `ViewSpecific`, catégories non-Model. En cas d'échec du lot, retomber sur une copie élément par élément et compter les échecs.
14. Géométrie de base (helpers à réutiliser) : profil cercle = 2 arcs (`Arc.Create(p1, p2, milieu)` ×2) ; `box()` = rectangle extrudé sur plan Z ; `cyl_dir(p0, p1, r)` = cylindre entre 2 points quelconques (plan normal à la direction, base u/v par produits vectoriels) ; polygone à n côtés pour prismes ; facettes planes par extrusion fine sur plan calculé (normal = produit vectoriel des arêtes).
15. Changement de type en masse : `element.ChangeTypeId(targetId)` ; le diamètre nominal d'un tuyau = `RBS_PIPE_DIAMETER_PARAM` ; les raccords ne suivent pas le changement de type des tuyaux — prévenir l'utilisateur.
16. Sous-projets : `FilteredWorksetCollector(doc).OfKind(WorksetKind.UserWorkset)` ; affectation d'un élément via `ELEM_PARTITION_PARAM`. En maquette partagée, les éléments empruntés par d'autres font échouer les écritures — compter et signaler.
17. Filtres de vue : `ParameterFilterElement.Create` + `ParameterFilterRuleFactory.CreateContainsRule(ElementId(BuiltInParameter.RBS_SYSTEM_NAME_PARAM), motcle)` ; vérifier les catégories avec `ParameterFilterUtilities.GetAllFilterableCategories()` ; motif plein via `FillPatternElement` avec `IsSolidFill`. Appliquer les mots-clés courts avant les longs (priorité aux plus spécifiques).
18. Nom d'un élément type : `Element.Name.__get__(el)` (le getter direct échoue parfois en IronPython).

## Générateurs de familles (modèle éprouvé)

Pour « crée-moi une famille de X d'après cette photo/fiche » :
1. Demander les dimensions clés en un seul dialogue (`"800,400,2000"`), avec défauts réalistes tirés de la photo/fiche.
2. `app.NewFamilyDocument(rft)` avec le gabarit générique métrique (piège n°9), définir la catégorie (`OwnerFamily.FamilyCategory`), créer les matériaux, construire la géométrie en formes simples empilées (boîtes, cylindres, prismes, facettes) — silhouette reconnaissable plutôt que détail exact.
3. Paramètres réglables demandés (hauteur de support…) → association d'extrusion (piège n°5), le reste par régénération : relancer le bouton = nouvelle taille (SaveAs + LoadFamily écrasent la famille, les instances placées se mettent à jour).
4. `SaveAs` dans `%TEMP%` avec `OverwriteExistingFile`, `LoadFamily`, placement optionnel (`PickPoint` + `NewFamilyInstance`, tout dans try/except silencieux).
5. Nommer les types d'après les dimensions (`"L4000 x l600 x H1500"`).

## Réflexes de livraison

- Un bouton = un besoin ; les paramétrages variables passent par les dialogues, pas par des variantes de code.
- Toujours terminer par `forms.alert` récapitulatif (compte d'éléments traités, erreurs, prochaine étape pour l'utilisateur).
- try/except par élément dans les boucles de masse : un échec ne doit jamais bloquer le lot ; rapporter les échecs.
- Dans la réponse à l'utilisateur : rappeler **Reload**, donner le mode d'emploi en 2-4 étapes numérotées, signaler les limites connues (raccords, emprunts workshared, transparence).
- Les listes de choix doivent afficher des infos utiles (compte d'éléments, dimensions, catégorie) pour choisir en connaissance de cause.


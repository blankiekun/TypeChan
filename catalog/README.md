# TypeChan skin catalog

The skins that the TypeChan store offers. GitHub Actions turns this folder into a static site with a `catalog.json`.

## Submit a skin

Open a pull request that adds one folder, `catalog/skins/<id>/`, with exactly these files:

| File | Rules |
|---|---|
| `theme.ssf` | The skin, at most 20 MiB. TypeChan must be able to import it. |
| `meta.json` | The fields below, and no others. |

The `<id>` has 1 to 64 characters from `a-z`, `0-9` and `-`, and does not start with `-`. Do not change it later.

```json
{
  "name": "Night Garden",
  "author": "Example Author",
  "tags": ["dark", "flowers"],
  "license": "CC-BY-4.0",
  "source": "https://example.org/night-garden",
  "animated": false
}
```

- `name` and `author`: 1 to 80 characters.
- `tags`: at most 10, each up to 30 characters.
- `source`: the `https://` page where the work was published under its licence. For your own work, link to your profile or project page.
- `animated`: `true` if the skin contains animation.

## Licences

**Only original or openly licensed skins are accepted.** You must have made the skin, or its author must have released it under one of these licences:

`CC0-1.0`, `CC-BY-3.0`, `CC-BY-4.0`, `CC-BY-SA-3.0`, `CC-BY-SA-4.0`, `MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `GPL-2.0-or-later`, `GPL-3.0-only`, `GPL-3.0-or-later`

Licences that forbid changes or commercial use (ND, NC) are not accepted. Skins from Sogou's gallery are not accepted unless their author published them under a licence above. The same goes for skins that show characters or logos you have no rights to. Users can still import such skins from their own files.

## What happens next

1. The automatic check validates the files, imports the skin in a throwaway folder and draws its preview from the result. It has no secrets and cannot change the repository.
2. A person checks the licence, the source and the preview (in the `site` file attached to the check), then merges.
3. The site is rebuilt and published.

The preview shows a vertical candidate list, as the store installs it. It is a still image, also for animated skins.

## Check it yourself

This needs PySide6 and a Japanese font. From the project root, with a folder that does not exist yet:

```sh
python catalog/build.py /tmp/typechan-site
```

It prints each problem it finds. It writes nothing unless every skin passes.

## For maintainers

- In the repository settings, set Pages to deploy from GitHub Actions. The workflow publishes only from `main`.
- To host a catalog elsewhere, serve the built folder over HTTPS. Users add its `catalog.json` address with `typechan store source add URL`. The skins and previews must be on the same server as `catalog.json`, and redirects to another server are refused.

## Format of catalog.json

```json
{
  "catalog_version": 1,
  "skins": [
    {
      "id": "night-garden",
      "name": "Night Garden",
      "author": "Example Author",
      "tags": ["dark", "flowers"],
      "preview": "skins/night-garden/preview.png",
      "download": "skins/night-garden/theme.ssf",
      "sha256": "<64 lowercase hex digits>",
      "size": 123456,
      "license": "CC-BY-4.0",
      "source": "https://example.org/night-garden",
      "animated": false
    }
  ]
}
```

The app refuses a catalog with missing, unknown or invalid fields. Any change to the fields needs a new `catalog_version`.

# Deploy (GitHub Pages, project site)

This directory (`khai-site/`) is intended to be published as the site root for the GitHub Pages **project** site.

## Canonical base URL
- `https://biswajitroybardhan.github.io/awesome-repo/`

All public links in the site should use this base (or site-relative paths that resolve under it).

## Suggested publish method (from repo root)
1. Ensure `khai-site/` contains the site files and `.well-known/security.txt`.
2. Publish to the `gh-pages` branch (example flow):
   - Create/update a clean worktree for `gh-pages`.
   - Copy contents of `khai-site/` into the worktree root.
   - Ensure `.nojekyll` exists at the worktree root if needed.
   - Commit and push `gh-pages`.
3. In GitHub: **Settings → Pages**, set source to branch `gh-pages`, folder `/ (root)`.

## Verify after deploy
- `https://biswajitroybardhan.github.io/awesome-repo/` loads.
- `https://biswajitroybardhan.github.io/awesome-repo/.well-known/security.txt` loads.
- `robots.txt` and `sitemap.xml` reference the correct base URL.
- Contact email shown is `biswajjitroybardhan@gmail.com` (monitoring unconfirmed).

## Do not
- Do not point production guidance at `KHAI.com` or `khaifoods.in` unless you control DNS/hosting for those domains.
- Do not claim monitored mailboxes without confirmation.
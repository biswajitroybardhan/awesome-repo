# Deploying the static site — runbook

The site in this folder is plain HTML, CSS and JavaScript: no build step and no runtime
network calls. It is published as a GitHub Pages project site:

`https://biswajitroybardhan.github.io/awesome-repo/`

Current deployment: branch `gh-pages` (repository root), published 2026-12-02. The live
pages are verified after each publish with the checks in section 2.

## 1. Publish

The site is host-agnostic. GitHub Pages is used today because it is free and needs no DNS
control; the public base URL is the project path above.

- Publish the **contents** of `khai-site/` at the branch root, not the folder itself.
- Keep these files at the root: `index.html`, `privacy.html`, `security.html`,
  `robots.txt`, `sitemap.xml`, `_headers`, and the hidden `.well-known/security.txt`.
- Add an empty `.nojekyll` file so paths beginning with `_` and the `.well-known` folder
  are served unchanged.
- Serve over HTTPS. Several pages reference `https://biswajitroybardhan.github.io/awesome-repo/...`
  as their canonical URL; HTTP would conflict with those references.
- Do not add a build step or a CDN script. That would break the site's no-network design.
- Do not publish `tools/`, `README.md`, `DEPLOY.md` or `MAILBOXES.md`; they are repository
  documentation, not site content.

GitHub Pages publish (throwaway branch, contents only):

```powershell
$stage = Join-Path $env:TEMP 'khai-pages-publish'
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory $stage | Out-Null
Copy-Item khai-site\* $stage -Recurse -Force
Copy-Item khai-site\.well-known (Join-Path $stage '.well-known') -Recurse -Force
Remove-Item (Join-Path $stage 'tools') -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item (Join-Path $stage 'README.md'),(Join-Path $stage 'DEPLOY.md'),(Join-Path $stage 'MAILBOXES.md') -Force -ErrorAction SilentlyContinue
New-Item -ItemType File (Join-Path $stage '.nojekyll') | Out-Null
Push-Location $stage
git init -q
git checkout -q -b gh-pages
git add -A
git commit -q -m 'Publish Khai static site'
git push --force https://github.com/biswajitroybardhan/awesome-repo.git gh-pages
Pop-Location
```

A custom domain requires DNS entries under the domain owner's control. None is configured.

### Security headers on GitHub Pages

GitHub Pages does **not** read `_headers` and does not let a project set a CSP,
`X-Frame-Options`, `Referrer-Policy` or `Permissions-Policy`. The file is kept for hosts
that support it (Netlify reads it automatically; S3/CloudFront and a normal web server
need the same values in host configuration). If those headers are required, deploy to a
host that supports them instead of GitHub Pages. HSTS on `github.io` is controlled by GitHub.

## 2. Verify after publishing

```powershell
$pages = 'index.html','functions.html','blueprint.html','hospital.html',
         'assistant.html','demo.html','security.html','privacy.html',
         'robots.txt','sitemap.xml','.well-known/security.txt'
foreach ($p in $pages) {
  try { $r = Invoke-WebRequest "https://biswajitroybardhan.github.io/awesome-repo/$p" -UseBasicParsing
        "{0} {1}" -f $r.StatusCode, $p }
  catch { "FAIL $p : $($_.Exception.Message)" }
}
```

All eleven must return 200. The exact privacy URL that must be live is
`https://biswajitroybardhan.github.io/awesome-repo/privacy.html`.

Check that the contact and canonical values are the corrected ones:

```powershell
(Invoke-WebRequest https://biswajitroybardhan.github.io/awesome-repo/privacy.html -UseBasicParsing).Content -match 'biswajjitroybardhan@gmail.com'
(Invoke-WebRequest https://biswajitroybardhan.github.io/awesome-repo/.well-known/security.txt -UseBasicParsing).Content
```

On a host that honours `_headers`, also check the security headers:

```powershell
$r = Invoke-WebRequest https://biswajitroybardhan.github.io/awesome-repo/ -UseBasicParsing
$r.Headers['Content-Security-Policy']
$r.Headers['X-Content-Type-Options']
$r.Headers['Referrer-Policy']
```

The CSP must include `connect-src 'none'`; the other two must be `nosniff` and `no-referrer`.
On GitHub Pages these are expected to be absent; use `-SkipHeaders` below.

Verify the downloadable APK too:

```powershell
Invoke-WebRequest https://biswajitroybardhan.github.io/awesome-repo/files/khai-tracker-1.0.0.apk -OutFile apk-check.apk
(Get-FileHash apk-check.apk -Algorithm SHA256).Hash.ToLowerInvariant()
Get-Content khai-site\files\khai-tracker-1.0.0.apk.sha256
```

The two hashes must match. The pinned value at the time this runbook was written was
`40803ec96f6068ffe4dc863f7a429e496db33fa42c7424e9110e377d1c693b4f`.

The same page and APK checks are available as one script; add `-SkipHeaders` on GitHub Pages:

```powershell
powershell -File khai-site\tools\verify_deploy.ps1 -BaseUrl https://biswajitroybardhan.github.io/awesome-repo -SkipHeaders
```

It exits non-zero if a check fails. It does not publish anything.

## 3. Before public launch

- Confirm the single contact mailbox exists and is monitored; monitoring is currently
  unconfirmed (`MAILBOXES.md`).
- Replace the unconfirmed-monitoring wording in `privacy.html` section 10 and
  `security.html` section 11 only when monitoring is genuinely in place.
- Remove any staging/noindex directive if one was added during development.
- Record the deployment URL and the date in the release ticket.

Deployment is not complete until step 2 passes on the public URL.

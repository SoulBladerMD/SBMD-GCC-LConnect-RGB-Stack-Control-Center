# Publishing the repository

Target repository:

<https://github.com/SoulBladerMD/SBMD-GCC-LConnect-RGB-Stack-Control-Center>

## 1. Create the empty GitHub repository

Create a **public** repository named:

`SBMD-GCC-LConnect-RGB-Stack-Control-Center`

Do not initialize it with a README, `.gitignore`, or license because all three
are already included here.

## 2. Push the prepared source

Open PowerShell in this directory:

```powershell
git init -b main
git add .
git commit -m "Initial public beta"
git remote add origin https://github.com/SoulBladerMD/SBMD-GCC-LConnect-RGB-Stack-Control-Center.git
git push -u origin main
```

GitHub may ask you to authenticate through the browser or Git Credential
Manager. Never paste a personal access token into a tracked project file.

## 3. Enable repository features

In GitHub repository settings:

1. Enable **Issues** and optionally **Discussions**.
2. Enable **Sponsorships**. `.github/FUNDING.yml` already contains GitHub
   Sponsors and the PayPal donation URL.
3. Under code security, enable **Private vulnerability reporting** so the link in
   `SECURITY.md` can be used.
4. Protect `main` after the first push and require the **Tests** workflow before
   merging pull requests.

The GitHub Sponsors button becomes useful after the `SoulBladerMD` Sponsors
profile is approved and published.

## 4. Publish the first automated release

The tag below triggers `.github/workflows/release.yml`. It runs all tests, builds
a clean ZIP from the example configurations, and creates the GitHub Release.

```powershell
git tag -a v0.7.0-beta.1 -m "SBMD RGB Stack Control Center v0.7.0 beta 1"
git push origin v0.7.0-beta.1
```

After the workflow finishes, verify that the release contains
`SBMD-GCC-LConnect-RGB-Stack-Control-Center-v0.7.0-beta.1.zip` and that the
Sponsor button is visible near the repository title.


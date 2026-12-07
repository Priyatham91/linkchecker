# WebSlinger 🕷️

WebSlinger scans help center articles and reports links that need attention: broken destinations, redirects, login walls, and possible stale link labels. Upload a list of source article URLs; WebSlinger reads each page and checks its internal links.

## What WebSlinger checks

WebSlinger scans links inside the source articles you provide and checks destinations on the configured help center domains. Links to other websites are skipped.

For linked help articles, WebSlinger can also compare the link label with the live article title and flag likely mismatches for a writer to review.

## Before you start

Choose the option that fits how you received WebSlinger:

- **Windows users without Python:** use the packaged `WebSlinger.exe`. It does not require Python to run.
- **macOS/Linux users or developers:** run from source with Python 3.10 or later.
- **Windows maintainers building the executable:** Python 3.11 or later is needed to build it.
- An Excel (`.xlsx`) or CSV file with a **Live** or **Publish URL** column.
- The hostname or hostnames for the help center you want to scan, set in `config.yaml`.

This repository includes the Windows build files (`build_exe.bat` and `WebSlinger.spec`), but does not contain a prebuilt `WebSlinger.exe`. The build steps below create it under `dist\WebSlinger.exe`.
The example domains in `config.yaml` are placeholders. Replace them with hostnames such as `help.example.org` (do not include `https://` or a path) before scanning. WebSlinger reads article titles from the pages themselves; spreadsheet title columns are ignored.

## Run WebSlinger

### Packaged Windows app (no Python required)

Use the `WebSlinger.exe` provided with the release or distribution package. The executable is not included in this source checkout; see **Build the Windows executable** below if you are preparing a package.

1. Double-click `WebSlinger.exe`.
2. On first launch, WebSlinger creates a `config.yaml` file next to the executable. Edit its `internal_domains` values to match your help center before scanning.
3. Your browser opens at `http://127.0.0.1:5000`. If it does not, enter that address in your browser.
4. Upload your article list, select **Start Scan**, then select **Download Report** when the scan finishes.

Keep the console window open while using the app. Closing it stops the local server. WebSlinger runs locally and does not upload your spreadsheet or report to a separate service.

### Run from source

This option is for macOS/Linux users and developers. From the repository folder, create a virtual environment, install the dependencies, and start WebSlinger.

On macOS or Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

On Windows PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install -r requirements.txt
py app.py
```

Open `http://127.0.0.1:5000`, upload your article list, and select **Start Scan**. Press Ctrl+C in the terminal to stop WebSlinger.

### Build the Windows executable

On a Windows build machine with Python 3.11 or later, install the project dependencies and run the included build script:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
.\build_exe.bat
```

The finished executable is `dist\WebSlinger.exe`. Include that file in the release or distribution package for Windows users who do not have Python. The first run creates an editable `config.yaml` beside the executable.


## Scan your articles

1. Export a list of articles from your content management system.
2. Keep the **Live** or **Publish URL** column containing the articles to scan.
3. Save the file as Excel (`.xlsx`) or CSV.
4. On the home page, drag the file into the upload area or select **browse files**.
5. Select **Start Scan**.
6. Watch the activity log as WebSlinger fetches source articles and validates unique destinations.
7. Select **Download Report** when the scan finishes.

The scan uses concurrent requests and reuses results for duplicate destinations, so time depends on the number of unique links and the configured request delay.

## Read the report

The Excel report has six tabs:

1. **Dashboard** — scan totals and a per-article issue summary.
2. **Fix Now** — destinations confirmed as broken or permanently removed.
3. **Update Links** — destinations that redirect to a different URL.
4. **Needs Review** — links WebSlinger could not verify automatically, such as login-required or unreachable destinations.
5. **All Issues (Raw)** — unformatted issue data for filtering or export.
6. **Link Text Review** — possible stale link labels compared with live destination article titles.

### How Link Text Review works

For internal links that look like help article URLs (paths containing `/answer/`, `/article/`, or `/articles/`), WebSlinger fetches the destination page and reads its first `<h1>`, falling back to the page `<title>`. It uses that live title, never a title from the spreadsheet.

WebSlinger normalizes the link label and title, then compares their character-level similarity. It lists a possible mismatch when both strings are at least 12 characters and the similarity score is between 45% and 97%. Generic labels such as “Learn more” and “Click here,” exact matches, failed pages, and login pages are skipped. The report also includes the source article, nearby paragraph/list/table text, destination URL, live title, and similarity score.

This is a review aid, not a correctness verdict. A descriptive link can intentionally use wording different from the target title, and a changed title may be too different for this heuristic to catch. Review the surrounding context before editing.

### WebSlinger interface screenshots

These screenshots show an isolated sample run with fictional article data. They do not show a real help center or production URLs.

![WebSlinger article upload screen](docs/screenshots/scan-upload.png)

![WebSlinger scan-complete screen with sample results](docs/screenshots/scan-complete.png)

### Report screenshots

These are screenshots of the actual Excel report generated from an isolated sample run. The article content is fictional; the destination shown in Link Text Review is a local test URL.

![WebSlinger sample report Dashboard tab](docs/screenshots/report-dashboard.png)

![WebSlinger sample report Link Text Review tab showing a possible mismatch](docs/screenshots/link-text-review.png)

## What the statuses mean

| Status | What it means |
|---|---|
| **Broken** | The page returned a “not found” error (404). |
| **Gone** | The page confirms it was intentionally removed (410). |
| **Redirect** | The link works, but forwards to a different URL. |
| **Login Wall** | The link redirects to a sign-in page, so WebSlinger cannot see the real destination. |
| **Timeout** | The page took too long to respond. |
| **Access Denied** | The server refused the request (403). |
| **Server Error** | The destination site had a server problem (500s). |
| **Rate Limited** | The destination site is blocking WebSlinger for sending too many requests too quickly. |
| **OK** | The link works as expected. It is not shown in issue tabs. |

## Troubleshooting

**The scan is taking a long time.**
Large lists and many unique links take longer. WebSlinger validates unique destinations concurrently; increasing `request_delay_ms` in `config.yaml` can also slow requests.

**WebSlinger will not start, or the browser does not open.**
Go to `http://127.0.0.1:5000` manually. If that does not work, check whether another program is using port 5000.

**I cannot find my report.**
The report downloads to your browser’s default downloads folder as `broken_links.xlsx`.

## Good to know

- WebSlinger checks only the hostnames listed in `internal_domains`.
- An article that cannot be fetched is skipped while the rest of the scan continues.
- Each unique destination is checked once and the cached result is reused for every source article that links to it.
- The report is based on HTTP responses; links that require authentication may need manual review.

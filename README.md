# WebSlinger 🕷️

WebSlinger scans your help center articles and finds links that need attention — broken links, redirects, login walls, and more. Upload a list of articles, and WebSlinger checks every link inside them and gives you a report you can act on.

## What WebSlinger checks

WebSlinger opens each article you give it, finds every link that points to your help center, and checks whether each one still works. It groups the results so you know exactly what to fix first.

WebSlinger only checks links to your help center — it skips links to outside websites.

## Before you start

You need:

- **WebSlinger.exe** — ask your team for a copy.
- **A list of articles** — an Excel (`.xlsx`) or CSV file with a column of article URLs. See [Prepare your article list](#prepare-your-article-list).

You don't need to install Python or any other software. WebSlinger runs as a standalone program.

## Run WebSlinger

1. Double-click **WebSlinger.exe**.
2. Wait a few seconds. Your browser opens automatically to `http://127.0.0.1:5000`.
3. If your browser doesn't open, go to that address yourself.

WebSlinger runs entirely on your computer. It doesn't send your data anywhere else.

> **Note:** Keep the command window open while you use WebSlinger. Closing it stops the program.

## Prepare your article list

1. Download a list of articles from the CCMS.
2. Delete all columns except:
   - **URN ID**
   - **Title** of the article
   - **Live** or **Publish URL** of the article
3. Save the file as Excel (`.xlsx`) or CSV.

WebSlinger only reads the **Publish URL** (or **Live URL**) column to know which articles to scan. Keeping URN ID and Title in the file is fine — WebSlinger ignores columns it doesn't need.

## Scan your articles

1. On the WebSlinger home page, drag your file into the upload area, or select **browse files** to choose it.
2. Select **Start Scan**.
3. Watch the activity log while WebSlinger works through two steps:
   - **Scouting Articles** — WebSlinger downloads each article.
   - **Testing the Web** — WebSlinger checks every unique link it found.
4. When the scan finishes, select **Download Report** to save the Excel file.

A scan of 100 articles typically takes a few minutes. Larger lists take longer, since WebSlinger has to check every link one by one.

## Read the report

The report is an Excel file with five tabs. Open the tabs in this order:

### 1. Dashboard

Your starting point. Shows how many articles you scanned, how many links had issues, and a breakdown by article so you can see which articles need the most attention.

### 2. Fix Now

Links that are confirmed broken or removed. **Start here.** These links return an error every time someone clicks them, so they have the biggest impact on your readers.

If your team has CodeSearch code search set up, this tab also shows a **Search in CodeSearch** link for each broken link, so you can check whether anything in code still references it before removing it from the article.

### 3. Update Links

Links that redirect to a different page than the one in the article. The link still works, but it's pointing to an outdated URL. Update the article to link directly to the new address.

### 4. Needs Review

Links WebSlinger couldn't confirm automatically — for example, a page that requires you to log in first, or one that took too long to respond. Open these links yourself to check what's going on.

### 5. All Issues (Raw)

Every issue in one place, without formatting. Use this tab if you want to filter, sort, or copy data into another tool.

## What the statuses mean

| Status | What it means |
|---|---|
| **Broken** | The page returned a "not found" error (404). |
| **Gone** | The page confirms it was intentionally removed (410). |
| **Redirect** | The link works, but forwards to a different URL. |
| **Login Wall** | The link redirects to a sign-in page, so WebSlinger can't see the real destination. |
| **Timeout** | The page took too long to respond. |
| **Access Denied** | The server refused the request (403). |
| **Server Error** | The destination site had a server problem (500s). |
| **Rate Limited** | The destination site is blocking WebSlinger for sending too many requests too quickly. |
| **OK** | The link works as expected. Not shown in issue tabs. |

## Troubleshooting

**The scan is taking a long time.**
This is normal for large article lists — WebSlinger checks every link individually to give you accurate results. Leave it running; you'll see the activity log update as it works.

**WebSlinger won't start, or the browser tab doesn't open.**
Go to `http://127.0.0.1:5000` in your browser manually. If that doesn't work, make sure no other program is already using port 5000, then try again.

**I can't find my downloaded report.**
The report downloads to your browser's default downloads folder, named `broken_links.xlsx` — the same place any file you download normally ends up.

## Good to know

**Does WebSlinger check external links, or only my help center?**
Only your help center. Links to other websites are skipped.

**What if one of my articles can't be opened?**
WebSlinger skips that article and continues with the rest of your list. It won't stop the whole scan.

**Is there a limit on how many articles I can scan?**
No fixed limit. Larger lists just take longer, since WebSlinger checks every link one by one.

**If the same link appears in 50 articles, does WebSlinger check it 50 times?**
No. WebSlinger checks each unique link once and reuses the result for every article that contains it — so scans stay fast even with a lot of repeated links.

**How does WebSlinger decide a link is "Broken"?**
It's based on the response the destination page gives back — see [What the statuses mean](#what-the-statuses-mean) for the full list.

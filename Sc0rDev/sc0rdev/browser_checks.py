"""Fixed offline browser checks. Only Docker executes this guest script."""

RUN_BROWSER = r"""
import sys
from pathlib import Path
from urllib.parse import urlsplit
sys.path.insert(0,"/opt/sc0r-browser")
from playwright.sync_api import sync_playwright, expect

web = Path("/sc0r-input/web")
project = {"id":"fixture","title":"Synthetic episode","status":"importing","assets":[],"jobs":[]}
bootstrap = {"projects":[project],"profiles":[{"id":"fixture","name":"Fixture"}],"jobs":[],
             "settings":{},"preferences":{}}
static = {"/":("index.html","text/html"),"/static/app.js":("app.js","text/javascript"),
          "/static/workspace.js":("workspace.js","text/javascript"),"/static/style.css":("style.css","text/css")}
with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True,args=["--disable-dev-shm-usage"])
    page = browser.new_page(viewport={"width":1024,"height":850})
    page.set_default_timeout(4500)
    errors = []
    pending_picker = []
    preference_failure = [False]
    script = (web/"app.js").read_text(encoding="utf8")
    explicit_picker = "No files selected" in script
    page.on("pageerror",lambda err: errors.append(str(err)))
    def route(request):
        url = urlsplit(request.request.url)
        if url.hostname != "studio.test":
            request.abort()
            return
        if url.path in static:
            name, mime = static[url.path]
            request.fulfill(content_type=mime,body=(web/name).read_bytes())
        elif url.path in {"/api/bootstrap","/api/projects/fixture"}:
            request.fulfill(json=bootstrap if url.path.endswith("bootstrap") else project)
        elif url.path == "/api/projects/fixture/pick":
            if explicit_picker:
                pending_picker.append(request)
            else:
                request.fulfill(json={"cancelled":True})
        elif url.path == "/api/preferences" and preference_failure[0]:
            request.fulfill(status=422,json={"detail":"Synthetic preference failure"})
        else:
            request.fulfill(json={})
    def review_routes(request):
        url = urlsplit(request.request.url)
        if url.hostname == "studio.test":
            if url.path == "/api/music":
                request.fulfill(json=[
                    {"id":"one","title":"Desert winds","artist":"Fixture","duration":24,"approved":True},
                    {"id":"two","title":"Canyon","artist":"Fixture","duration":16}])
                return
            if url.path == "/api/scripts":
                request.fulfill(json=[{"id":"review","title":"Fixture script","sections":[
                    {"heading":"Intro","text":"Synthetic opening"},{"heading":"End","text":"Synthetic closing"}]}])
                return
        route(request)

    page.route("**/*",review_routes)
    page.goto("http://studio.test/")
    nav = page.get_by_role("navigation",name="Studio sections")
    dashboard = nav.get_by_role("button",name="Dashboard")
    importing = nav.get_by_role("button",name="Import Stream")
    current = nav.locator('[aria-current="page"]')
    expect(dashboard).to_have_attribute("aria-current","page")
    importing.focus()
    page.keyboard.press("Enter")
    expect(page.get_by_role("heading",name="Import Stream")).to_be_visible()
    expect(current).to_have_count(1)
    expect(importing).to_have_attribute("aria-current","page")
    assert dashboard.get_attribute("aria-current") is None

    page.evaluate("setDirty(true)")
    page.once("dialog",lambda dialog: dialog.dismiss())
    dashboard.focus()
    page.keyboard.press("Space")
    expect(importing).to_have_attribute("aria-current","page")
    expect(current).to_have_count(1)
    page.once("dialog",lambda dialog: dialog.accept())
    page.keyboard.press("Enter")
    expect(dashboard).to_have_attribute("aria-current","page")
    importing.click()

    for width in (320,375,760,1024):
        page.set_viewport_size({"width":width,"height":850})
        check = page.locator("#new-music")
        create = page.get_by_role("button",name="Create episode")
        check.focus()
        expect(check).to_be_focused()
        page.keyboard.press("Tab")
        expect(create).to_be_focused()
        bounds = create.bounding_box()
        assert bounds and bounds["x"] >= 0 and bounds["x"] + bounds["width"] <= width
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        if width <= 760:
            assert page.locator(".form-actions").evaluate("(el)=>getComputedStyle(el).flexDirection") == "column"

    if "nav button:focus-visible" in (web/"style.css").read_text(encoding="utf8"):
        dashboard.focus()
        page.keyboard.press("Tab")
        expect(importing).to_be_focused()
        assert importing.evaluate("(b)=>getComputedStyle(b).outlineOffset") == "-3px"
        if "scroll-margin-inline:8px" in (web/"style.css").read_text(encoding="utf8"):
            assert importing.evaluate("(b)=>getComputedStyle(b).scrollMarginInlineStart") == "8px"
            print("Sidebar focus scroll spacing check passed.")
        print("Sidebar focus ring check passed.")

    if explicit_picker:
        picker = page.locator('button[onclick="pickFiles()"]')
        if 'aria-describedby="import-reference-hint"' in script:
            expect(picker).to_have_accessible_description(
                "Choose files to reference the originals. Studio imports them in the background. Drag-and-drop creates a working copy.")
        with page.expect_request("**/api/projects/fixture/pick"):
            picker.click()
        expect(picker).to_have_attribute("aria-busy","true")
        expect(picker).to_be_disabled()
        if "Opening file picker" in script:
            expect(picker).to_have_text("Opening file pickerâ€¦")
        pending_picker.pop().fulfill(json={"cancelled":True})
        expect(page.locator("#notice")).to_have_text("No files selected")
        expect(picker).to_be_enabled()
        if "Opening file picker" in script:
            expect(picker).to_have_text("Choose files")
            print("Picker open and restored labels passed.")
        assert picker.get_attribute("aria-busy") is None
        print("Picker pending and cancellation checks passed with the mocked native chooser.")

    bootstrap["jobs"] = [{"id":"import-fixture","kind":"import","state":"waiting_for_resources",
                          "message":"Waiting for storage","stage":"Waiting","progress":0.4}]
    page.evaluate("refresh()")
    nav.get_by_role("button",name="Production Queue").click()
    expect(page.get_by_text("Waiting for storage")).to_be_visible()
    if 'role="progressbar"' in script:
        progress = page.get_by_role("progressbar",name="import progress")
        expect(progress).to_have_attribute("aria-valuenow","40")
        expect(progress).to_have_attribute("aria-valuemax","100")
        print("Import progress bar exposes its name and numeric value.")
    if 'esc(j.state.replaceAll' in script:
        expect(page.get_by_text("waiting for resources",exact=True)).to_be_visible()
        print("Multiword job status is displayed as readable text.")
    if 'aria-label="Pause ' in script:
        expect(page.get_by_role("button",name="Pause import job")).to_be_visible()
        expect(page.get_by_role("button",name="Cancel import job")).to_be_visible()
        print("Import queue actions identify the job in their accessible names.")

    if "Studio settings were saved, but creator preferences were not" in script:
        nav.get_by_role("button",name="Settings").click()
        save = page.get_by_role("button",name="Save settings")
        preference_failure[0] = True
        page.locator("#pref-pacing").fill("Synthetic pacing")
        if 'save.setAttribute("aria-describedby","unsaved")' in script:
            expect(save).to_have_attribute("aria-describedby","unsaved")
        save.click()
        expect(page.locator("#notice")).to_contain_text("Studio settings were saved, but creator preferences were not")
        expect(page.locator("#unsaved")).to_be_visible()
        preference_failure[0] = False
        save.click()
        expect(page.locator("#notice")).to_have_text("Settings saved")
        expect(page.locator("#unsaved")).to_be_hidden()
        if 'save.setAttribute("aria-describedby","unsaved")' in script:
            assert save.get_attribute("aria-describedby") is None
            print("Save button describes unsaved changes only while dirty.")
        print("Partial save, dirty-state retention and successful retry checks passed.")

    if 'id="track-summary"' in (web/"workspace.js").read_text(encoding="utf8"):
        nav.get_by_role("button",name="Music Library").click()
        expect(page.locator("#track-summary")).to_have_text("2 of 2 tracks")
        page.locator("#track-search").fill("  winds  ")
        expect(page.locator("#track-summary")).to_have_text("1 of 2 tracks")
        page.locator("#track-list summary").click()
        expect(page.locator("audio")).to_have_attribute("aria-label","Preview Desert winds")
        page.locator("#track-filter").select_option("excluded")
        expect(page.locator("#track-summary")).to_have_text("0 of 2 tracks")
        print("Music filter, result count and preview label passed.")

        nav.get_by_role("button",name="Script Studio").click()
        expect(page.locator('input[name="duration"]')).to_have_attribute("placeholder","For example, 60 seconds")
        workspace = (web/"workspace.js").read_text(encoding="utf8")
        if 'id="track-clear"' in workspace:
            nav.get_by_role("button",name="Music Library").click()
            expect(page.locator("#track-summary")).to_have_text("0 of 2 tracks")
            page.locator("#track-filter").select_option("all")
            expect(page.locator("#track-summary")).to_have_text("1 of 2 tracks")
            page.locator("#track-search").fill("winds")
            page.locator("#track-clear").click()
            expect(page.locator("#track-search")).to_have_value("")
            expect(page.locator("#track-search")).to_be_focused()
            expect(page.locator("#track-summary")).to_have_text("2 of 2 tracks")
            nav.get_by_role("button",name="Script Studio").click()
        page.get_by_role("combobox",name="Saved scripts").select_option("review")
        expect(page.get_by_role("button",name="Regenerate section 2")).to_be_visible()
        print("Script duration hint and section action names passed.")

    if "function episodeEvidence(" in script:
        project.update(status="needs_evidence",analysis_summary={
            "markers_matched":0,"transcribed_segments":0,
            "deep_screen":{"ran":True,"windows":36,"events":[],
                           "rejected":[{"source":"Fixture.mkv","at":12,"reason":"Sustained stillness"}]}})
        dashboard.click()
        page.evaluate("refresh()")
        expect(page.get_by_role("button",name="Retry analysis")).to_be_visible()
        page.get_by_role("button",name="Review evidence").click()
        expect(page.get_by_text("No first cut was created.",exact=False)).to_be_visible()
        expect(page.get_by_text("1 rejected windows")).to_be_visible()
        page.get_by_text("1 rejected windows").click()
        expect(page.get_by_text("Sustained stillness",exact=False)).to_be_visible()
        project.update(status="awaiting_voiceover",rough_preview="Rough/rough-preview.mp4")
        page.evaluate("refresh()")
        expect(page.get_by_role("heading",name="First cut")).to_be_visible()
        expect(page.locator("video").first).to_have_attribute("src","/files/fixture/Rough/rough-preview.mp4")
        print("Evidence failure, rejection list, retry action and first-cut player passed.")

    if "function pictureIndexView(" in script:
        project["picture_index"] = {"sources":[{"name":"Fixture.mkv","unique_seconds":20}],"shots":[
            {"label":"Opening","source":"Fixture.mkv","source_start":10,"source_end":20,"edit_start":0,
             "markers":[{"label":"Mixer setup","edit_time":2}]},
            {"label":"Payoff","source":"Fixture.mkv","source_start":25,"source_end":35,"edit_start":10,"markers":[]}]}
        page.evaluate("refresh()")
        page.get_by_text("Timeline and source markers",exact=True).click()
        page.get_by_role("searchbox",name="Find a shot or marker").fill("Mixer")
        expect(page.locator("#shot-results > li:visible")).to_have_count(1)
        expect(page.get_by_text("Mixer setup",exact=False)).to_be_visible()
        print("Timeline displays mapped source markers and filters shots by marker text.")


    assert not errors, errors
    print("Studio Chromium: named navigation, Enter/Space, canceled dirty navigation, current-page state and four viewport checks passed.")
    browser.close()
"""

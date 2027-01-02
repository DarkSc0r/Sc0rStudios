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
          "/static/workspace.js":("workspace.js","text/javascript"),"/static/style.css":("style.css","text/css"),
          "/static/editor.js":("editor.js","text/javascript"),"/static/editor.css":("editor.css","text/css")}
with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True,args=["--disable-dev-shm-usage"])
    page = browser.new_page(viewport={"width":1024,"height":850})
    page.set_default_timeout(4500)
    errors = []
    pending_picker = []
    preference_failure = [False]
    draft_payloads = []
    link_payloads = []
    knowledge_rows = [{"id":"row","field":"pacing","value":"Keep enough time for an explanation",
                       "status":"suggested","editor":None,"content_types":["tutorial"],"context":"",
                       "source":{"kind":"creator"},"confidence":"creator supplied"}]
    knowledge_revision = [0]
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
            if url.path == "/api/editorial-knowledge":
                if request.request.method=="POST":
                    body=request.request.post_data_json
                    assert body["revision"]==knowledge_revision[0] and body["id"]=="row"
                    knowledge_rows[0]["status"]=body["status"]
                    knowledge_revision[0]+=1
                request.fulfill(json={"entries":knowledge_rows,"revision":knowledge_revision[0],
                                      "editors":[],"changes":[],"applied":[]})
                return
            if url.path == "/api/projects/fixture/connected-events":
                payload = request.request.post_data_json
                link_payloads.append(payload)
                review = project["connected_events"]
                assert payload["revision"] == review["revision"]
                review["revision"] += 1
                if payload["action"] == "correct":
                    review["verified"] = [{**review["suggested"].pop(),
                                           "to":payload["new_to"],"subject":payload["subject"]}]
                    review["can_undo"] = True
                elif payload["action"] == "undo":
                    review["suggested"] = [original_link]
                    review["verified"] = []
                    review["can_undo"] = False
                request.fulfill(json={"revision":review["revision"]})
                return
            if url.path == "/api/projects/fixture/timeline-drafts/episode":
                if request.request.method == "GET":
                    request.fulfill(body="null",content_type="application/json")
                else:
                    payload = request.request.post_data_json
                    draft_payloads.append(payload)
                    cut = {"fps":30,"tracks":[{"id":"picture","kind":"picture","clips":[]}]}
                    if payload["action"]=="edit":
                        cut["tracks"].append({"id":payload["command"]["track"],"kind":"audio","clips":[]})
                    request.fulfill(json={"revision":"fixture-revision","cut":cut,"can_undo":True})
                return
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
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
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

    if "function styleDNAView(" in script:
        nav.get_by_role("button",name="Style DNA").click()
        expect(page.get_by_role("heading",name="Editorial knowledge")).to_be_visible()
        expect(page.get_by_text("Keep enough time for an explanation",exact=False)).to_be_visible()
        page.get_by_role("button",name="Approve",exact=True).click()
        expect(page.get_by_text("approved · Creator",exact=False)).to_be_visible()
        print("Style DNA workspace loaded and saved a reviewed knowledge entry.")
        nav.get_by_role("button",name="Episodes").click()

    if "function connectedEvents(" in script:
        original_link = {"from":"plan","to":"build","kind":"objective to action","shared_subjects":["refinery"],
                         "clock":"recording timestamps","basis":"creator marker"}
        project["connected_event_moments"] = [
            {"id":"plan","asset_id":"source1","label":"Plan refinery","start":12.25,"end":20,
             "marker":"Plan refinery","visual_leads":[]},
            {"id":"build","asset_id":"source2","label":"Build refinery","start":21,"end":29,
             "commentary":"Connect the refinery","visual_leads":[]},
            {"id":"other","asset_id":"source2","label":"Connect refinery","start":32,"end":37,"visual_leads":[]},
        ]
        project["connected_events"] = {"revision":0,"suggested":[original_link],"verified":[],
                                       "rejected":[],"can_undo":False}
        page.evaluate("refresh()")
        connected = page.locator("details").filter(has=page.get_by_text("Connected Events across recordings",exact=True))
        connected.locator("summary").first.click()
        expect(connected.get_by_role("heading",name="Suggestions requiring review (1)")).to_be_visible()
        expect(connected.get_by_role("heading",name="Creator-verified links (0)")).to_be_visible()
        connected.get_by_text("refinery · objective to action",exact=True).click()
        expect(connected.get_by_text("12.250 s",exact=False)).to_be_visible()
        connected.get_by_role("button",name="Correct endpoints").click()
        connected.get_by_role("combobox",name="Later moment").select_option("other")
        connected.get_by_role("button",name="Save corrected link").click()
        expect(connected.get_by_role("heading",name="Creator-verified links (1)")).to_be_visible()
        assert link_payloads[-1]["new_to"] == "other"
        connected.get_by_role("button",name="Undo last link edit").click()
        expect(connected.get_by_role("heading",name="Suggestions requiring review (1)")).to_be_visible()
        assert link_payloads[-1]["action"] == "undo"
        print("Cross-recording review, correction, stale-state revision and undo controls passed.")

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

    if "function draftEditor(" in script:
        page.get_by_text("Editable drafts",exact=True).click()
        page.get_by_role("button",name="Create draft").click()
        expect(page.get_by_text("Draft saved.",exact=True)).to_be_visible()
        page.get_by_role("button",name="Add audio track").click()
        expect(page.get_by_text(draft_payloads[1]["command"]["track"],exact=False)).to_be_visible()
        assert draft_payloads[0]["revision"] is None
        assert draft_payloads[1]["revision"]=="fixture-revision"
        assert draft_payloads[1]["command"]["kind"]=="audio"
        print("Editable drafts open, autosave and send versioned multitrack commands.")



    if (web/"editor.js").is_file():
        nav.get_by_role("button",name="Editing Workspace").click()
        editor=page.get_by_role("region",name="Editing workspace")
        expect(editor.locator("[data-ed=status]")).to_have_text("Create a draft to start editing")
        editor.get_by_role("button",name="Create draft").click()
        expect(editor.locator("[data-ed=status]")).to_have_text("Draft created and saved")
        editor.get_by_role("button",name="Add audio track").click()
        expect(editor.get_by_role("button",name="A1 · audio")).to_be_visible()
        expect(editor.get_by_role("button",name="Mute",exact=True)).to_be_visible()
        assert draft_payloads[-1]["command"]["kind"]=="audio"
        if "Master audio" in (web/"editor.js").read_text(encoding="utf8"):
            editor.get_by_text("Master audio",exact=True).click()
            editor.get_by_role("spinbutton",name="Master gain (dB)").fill("-3")
            editor.get_by_role("spinbutton",name="Normalize to LUFS",exact=False).fill("-18")
            editor.get_by_role("button",name="Save mix settings").click()
            expect(editor.locator("[data-ed=status]")).to_contain_text("Draft saved")
            final = draft_payloads[-1]["command"]
            assert final["action"]=="mix-settings" and final["master_gain_db"]==-3 and final["normalize_lufs"]==-18
            print("Editable master gain and loudness settings passed.")
        page.set_viewport_size({"width":390,"height":850})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        expect(editor.get_by_role("region",name="Multitrack timeline")).to_be_visible()
        print("Editing workspace draft creation, versioned track commands, inspector and mobile overflow passed.")
    assert not errors, errors
    print("Studio Chromium: named navigation, Enter/Space, canceled dirty navigation, current-page state and four viewport checks passed.")
    monitor = Path("/sc0r-input/monitor-ui")
    if monitor.is_dir():
        public = browser.new_page(viewport={"width":360,"height":800})
        public.set_default_timeout(6000)
        status = {"updated":1800000000,"paused":False,"controls":False,"autonomous_local":False,
            "session":{"status":"Idle","runtime_seconds":135,"watcher_online":True},
            "autonomous":{"items":[],"availability":{"Checkpointed":3,"Ready":2},
                "workload":{"ready":2,"estimated_ready_seconds":65,"samples":4},"running":True},
            "roadmap":[{"id":"GATE-0.3.0","kind":"gate","status":"Release hold","version":"0.3.0","title":"Production"},
                {"id":"F03","kind":"task","status":"Blocked","version":"0.3.0","title":"Footage intelligence","blocked_by":["F02"]}],
            "queue_progress":{"completed":3,"scoped":5},"development_active":[],"active":[],
            "history":[{"id":"fixture-search","title":"Validate a timeline","status":"Set aside","failure":"Local review rejected"}],
            "ollama":{"state":"Online","inference":"Idle","models":[]},"model_performance":[],
            "implementation_benchmark":{"attempts":3,"passed":2,"inference_seconds":32},
            "events":[],"escalations":[],
            "resources":{"cpu_percent":19},"samples":[{"at":1800000000,"cpu_percent":19},{"at":1800000008,"cpu_percent":25}]}
        outage = [False]
        def monitor_route(request):
            path = urlsplit(request.request.url).path
            if path == "/api/status":
                if outage[0]:
                    request.fulfill(status=503)
                else:
                    request.fulfill(json=status)
            else:
                name,mime = {"/status.js":("status.js","text/javascript"),"/monitor.css":("monitor.css","text/css"),
                    "/monitor-icon.svg":("monitor-icon.svg","image/svg+xml"),
                    "/monitor.webmanifest":("monitor.webmanifest","application/manifest+json")}.get(path,("index.html","text/html"))
                path = monitor/name
                request.fulfill(content_type=mime,body=path.read_bytes()) if path.is_file() else request.fulfill(status=404)
        public.route("http://monitor.test/**",monitor_route)
        public.goto("http://monitor.test/")
        expect(public.get_by_role("heading",name="Overview")).to_be_visible()
        expect(public.get_by_role("status").first).to_have_text("Connected")
        expect(public.get_by_role("button",name="Pause")).to_be_hidden()
        assert public.evaluate("document.documentElement.scrollWidth <= innerWidth")
        public.keyboard.press("Tab")
        expect(public.get_by_role("link",name="Skip to content")).to_be_focused()
        public.get_by_role("navigation",name="Primary navigation").get_by_role("link",name="Roadmap").click()
        public.get_by_text("0.3.0",exact=False).last.click()
        expect(public.get_by_text("Footage intelligence")).to_be_visible()
        public.get_by_role("navigation",name="Primary navigation").get_by_role("link",name="More").click()
        public.get_by_role("link",name="Checkpoints").click()
        public.get_by_role("searchbox").fill("nonexistent")
        expect(public.get_by_text("No matching entries")).to_be_visible()
        public.get_by_role("searchbox").fill("timeline")
        public.get_by_text("Validate a timeline",exact=True).click()
        expect(public.get_by_text("Local review rejected")).to_be_visible()
        public.set_viewport_size({"width":1440,"height":900})
        public.get_by_role("link",name="System resources").click()
        expect(public.get_by_text("19%",exact=True)).to_be_visible()
        expect(public.get_by_text("GPU busiest engine")).to_be_visible()
        expect(public.locator("svg polyline")).to_have_count(1)
        assert public.evaluate("document.documentElement.scrollWidth <= innerWidth")
        public.evaluate("Object.defineProperty(navigator, 'onLine', {value:true, configurable:true})")
        outage[0] = True
        expect(public.get_by_role("status").first).to_have_text("Connection lost",timeout=12000)
        outage[0] = False
        status["resources"]["cpu_percent"] = 26
        status["updated"] += 8
        expect(public.get_by_text("26%",exact=True)).to_be_visible(timeout=12000)
        addresses = ("/","/queue","/roadmap","/activity","/more","/checkpoints","/models","/resources","/settings")
        for width in (320,375,390,430,768,1440,1920):
            public.set_viewport_size({"width":width,"height":850})
            for address in addresses:
                public.goto("http://monitor.test"+address)
                expect(public.get_by_role("status").first).to_have_text("Connected")
                assert public.evaluate("document.documentElement.scrollWidth <= innerWidth"), (width,address)
                navigation=public.locator(".dock" if width<=850 else ".desktop-nav")
                expect(navigation).to_be_visible()
                assert all(row["height"]>=44 for row in navigation.locator("a").evaluate_all(
                    "items=>items.map(a=>({height:a.getBoundingClientRect().height}))")), (width,address)
                if width<=850:
                    assert public.locator(".dock").evaluate("bar=>getComputedStyle(bar).position==='fixed'")
        print("Sc0rDev monitor: all nine routes, seven requested viewports and minimum navigation targets passed.")
        print("Sc0rDev monitor: phone and desktop layout, keyboard entry, roadmap, search, real-sample graph, read-only controls, loss and recovery passed.")
    browser.close()
"""

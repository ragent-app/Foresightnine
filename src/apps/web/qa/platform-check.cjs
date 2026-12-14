// Independent, fixed expectations from Apple iOS/iPadOS 27 and macOS 27
// Text Styles and Inspect. Never infer the expected values from app CSS.
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");

function font(size, weight, lineHeight) {
  return {fontSize:size, fontWeight:weight, lineHeight, letterSpacing:0};
}
function samples(width) {
  const mac = width >= 900;
  const desktop = width === 1440;
  const dark = width === 900;
  const label = dark ? "rgb(255, 255, 255)" : mac ? "rgba(0, 0, 0, 0.85)" : "rgb(0, 0, 0)";
  const secondary = dark ? "rgba(255, 255, 255, 0.55)" : mac ? "rgba(0, 0, 0, 0.5)" : "rgba(60, 60, 67, 0.6)";
  const large = mac ? font(26,700,32) : font(34,700,41);
  const welcome = mac ? font(26,400,32) : font(28,400,34);
  const editor = font(17,400,22);
  // macOS Title 2 Emphasized and iOS Headline have different weights.
  const headline = font(17,mac?700:600,22);
  const row = mac ? font(15,400,20) : editor;
  const detail = mac ? font(13,400,16) : font(15,400,20);
  const segment = {height: mac ? 36 : 48, paddingTop:2, gap:4};
  const field = {...row, height: mac ? 36 : 52, borderRadius: mac ? 9 : 14};
  // Adjacent button hit areas tile the full capsule.
  const cluster = mac ? {width:80,height:40,gap:0,paddingTop:0} : {width:Math.max(88,Math.min(104,width-232)),height:44};
  return {
    signin: {
      ".login .heading":welcome,
      ".login .primary":{height:mac?36:50,gap:4},
    },
    sample:{".sample-report h2":mac ? headline : font(22,700,28)},
    landing:{".landing-notice":detail, ".landing-notice button":{width:44,height:44}},
    home: {
      ".home h1":{...welcome,color:label},
      ".composer textarea":{...editor,color:label},
      ".composer-home":{backgroundColor:dark ? "rgba(26, 26, 26, 0.5)" : "rgba(255, 255, 255, 0.7)"},
      ".composer .bar .icon-btn:first-child":{width:44,height:44},
      ".mode-picker":detail,
      ".resume":{...row,color:secondary},
      ...(mac ? {
        ".side":{width:256,backgroundColor:dark ? "rgba(12, 12, 12, 0.85)" : "rgba(250, 250, 250, 0.8)"},
        ".side .row":{...row,width:240,height:40},
        ".history-label":detail,
        ".side .search-open":{height:36,gap:3},
      } : {
        ".toolbar .icon-btn":{width:44,height:44},
        ".bar-cluster":{backdropFilter:"blur(6px)"},
        ".bottom-nav":{width:Math.min(width-32,346),height:62,paddingLeft:8,paddingTop:4,backdropFilter:"blur(6px)"},
        ".bottom-nav a[aria-current]":{...font(10,600,12),letterSpacing:-0.1,height:54,width:(Math.min(width-32,346)-16)/4},
        ".bottom-nav .tab-lens":{width:(Math.min(width-32,346)-16)/4+8,height:54,backgroundColor:"rgba(120, 120, 128, 0.16)"},
        ".bottom-nav .nav-glyph":{width:54,height:28},
      }),
    },
    mode:mac ? {".menu [role=menuitem]":{...font(13,400,16),height:24}} :
      {".action-sheet .group":{width:260,paddingTop:14,borderRadius:34}, ".action-sheet button.cancel":headline},
    report:{
      ".topic-title button":headline,
      ".toolbar .bar-cluster:last-child":cluster,
      ".ask":editor,
      ".answer-lead p":mac ? large : font(22,700,28),
      ".lead-reading > strong":large,
      ".answer-lead p + p":mac ? font(22,400,26) : font(20,400,25),
      ".md-table-scroll td":editor,
      ".chart-tools .seg":segment,
      ".chart-title":headline,
      ".composer-dock textarea":editor,
    },
    interrupted:{
      ".turn-outcome":{borderRadius:22},
      ".turn-outcome h3":mac ? large : font(22,700,28),
      ".turn-outcome .turn-limits p":{fontSize:17},
      ".turn-outcome .answer-suggestions button":{minHeight:44},
      ".review-section h3 button":mac ? large : font(22,700,28),
      ".ev-coverage strong":headline,
    },
    "coverage-dates":{
      ".ev-asof time":mac ? font(22,400,26) : headline,
    },
    "expanded-checks":{
      ".ev-identity":editor,
      ".ev-source b":mac ? large : width===320 ? font(22,700,28) : font(28,700,34),
      ".ev-metric .ev-title":mac ? font(22,700,26) : font(20,600,25),
      ".ev-source .site-icon":{width:mac?24:20,height:mac?24:20},
    },
    process:{
      ".usage-facts dt":row,
      ".usage-facts dd":font(mac?15:17,600,mac?20:22),
      ".pt-list.in-panel":{borderRadius:22},
      ".pt-list .pt-row":row,
    },
    proof:{".panel header h2":headline},
    reader:{".reader-text":mac ? font(22,400,26) : font(20,400,25)},
    running:{".live-turn-title":headline, ".live-turn-time":detail, ".live-now-text":row, ".ask":editor},
    desktopCompare:{".peer-title":large,".peer-table":editor},
    compare:{".pair-metric dt":row, ".peer-title":large, ".peer-view .seg":segment,".pair-head strong":{height:44}, ".pair-head select":{height:44}, ".peer-pair dd":font(20,600,25)},
    holding:{".assets-page h1":large,".assets-page .seg":segment, ".holding-row input":field, ".holding-row select":field},
    confirm:{".confirm":{width:Math.min(width-32,mac?260:300)}, ".confirm h2":headline},
    updates:{".event-run .event-group":row, ".event-shared":editor, ".inbox-header h1":large, ".event-title .inbox-headline":width>=1120?font(17,700,22):mac?font(15,600,20):font(20,600,25), ".event-row .inbox-summary":editor},
    settings:{".tools-index h1":large,".tool-row:not([aria-current])":{...row,height:mac?40:52,gap:16},
      ...(desktop ? {".tool-row[aria-current]":font(15,600,20)} : {})},
    sources:{".switch span":{height:28,width:64}, ".provider .btn":{height:mac?36:50}},
    darkSettings:{
      ".appearance .seg":{...segment,backgroundColor:mac?"rgba(255, 255, 255, 0.08)":"rgba(118, 118, 128, 0.24)"},
      ".appearance .seg button":detail,
      ...(desktop ? {".settings-split .settings-content > h2":font(22,700,26)} : {".prefs h1":large}),
    },
  };
}

// Optional second source of truth for both appearances, independent of the generator.
function sketchHome(kit, mac, mode) {
  function style(role, bold = false) {
    const key = mac ? (bold ? "Emphasized" : "Default") : (bold ? "2 Bold" : "1 Default");
    const text = kit[role][key].text.$value;
    return {fontSize:text.fontSize.value, fontWeight:text.fontWeight,
      lineHeight:Math.round(text.lineHeight * text.fontSize.value), letterSpacing:text.letterSpacing.value};
  }
  function color({hex,alpha}) {
    const rgb = hex.slice(1).match(/../g).map(n => parseInt(n,16)).join(", ");
    return alpha === 1 ? "rgb(" + rgb + ")" : "rgba(" + rgb + ", " + alpha + ")";
  }
  return {
    ".home h1":{...style(mac ? "01 LargeTitle" : "02 Title1"),color:color(kit.Labels[mode]["1 Primary"].$value)},
    ".composer textarea":style(mac ? "03 Title2" : "06 Body"),
    ".resume":{...style(mac ? "04 Title3" : "06 Body"),color:color(kit.Labels[mode]["2 Secondary"].$value)},
    ".composer":{backgroundColor:color(kit["Liquid Glass"][mode]["Regular - Large"].fills[0].$value)},
    ...(mac ? {
      ".side":{backgroundColor:color(kit.Sidebar.Background[mode].Active.fills[0].$value)},
      ".side .row":style("04 Title3"),
    } : {".bottom-nav .tab-lens":{backgroundColor:color(kit.Fills[mode]["2 Secondary"].$value)},
      ".bottom-nav":{backgroundColor:color(kit["Liquid Glass"][mode]["Regular - Small"].fills[mode==="Dark" ? 1 : 0].$value)},
      ".bottom-nav a":{color:color(kit["Labels - Liquid Glass"][mode]["1 Primary"].$value)}}),
  };
}

// Collect all mismatches before failing so one regression cannot hide another.
function platformCheck(width, output) {
  const expected = samples(width);
  const rows = [];
  async function measure(page, stage, group, results) {
    if (!group) return;
    const measured = await page.evaluate(spec => {
      const results = [];
      for (const [selector, properties] of Object.entries(spec)) {
        const el = [...document.querySelectorAll(selector)].find(n=>n.getClientRects().length);
        if (!el) { results.push({selector, property:"visible",expected:true,actual:false}); continue; }
        const css = getComputedStyle(el);
        for (const [property, expected] of Object.entries(properties)) {
          const value = css[property];
          const actual = typeof expected === "string" ? value :
            property === "letterSpacing" && value === "normal" ? 0 : parseFloat(value);
          results.push({selector,property,expected,actual});
        }
      }
      return results;
    }, group);
    results.push(...measured.map(entry=>({width,stage,...entry})));
  }
  async function check(page, stage) {
    await measure(page, stage, expected[stage], rows);
    const directory = process.env.APPLE_KIT_DIR;
    if (!directory || stage !== "home" || ![390,1440].includes(width)) return;
    const mac = width >= 900;
    const kit = JSON.parse(fs.readFileSync(path.join(directory, mac ? "macOS27-tokens.json" : "iOS27-tokens.json"), "utf8"));
    const direct = [];
    await page.locator(".resume").waitFor();
    for (const mode of ["Dark", "Light"]) {
      await page.emulateMedia({colorScheme:mode.toLowerCase()});
      await page.evaluate(async () => {
        // Force style resolution and wait for theme transitions, excluding looping brand animations.
        getComputedStyle(document.body).color;
        await Promise.allSettled(document.getAnimations().filter(a => a instanceof CSSTransition).map(a => a.finished));
      });
      await measure(page, mode, sketchHome(kit, mac, mode), direct);
    }
    if (output) fs.writeFileSync(path.join(output,"raw-"+width+".json"),JSON.stringify(direct,null,2));
    console.log("Sketch metrics", width, direct.length);
    assert.deepEqual(direct.filter(r=>r.actual!==r.expected), []);
  }
  function finish() {
    const failures = rows.filter(r=>r.actual!==r.expected);
    if (output) fs.writeFileSync(path.join(output,"platform-"+width+".json"),JSON.stringify(rows,null,2));
    console.log("Platform metrics",width,rows.length,"mismatches",failures.length);
    assert.deepEqual(failures,[]);
  }
  return {check,finish};
}
module.exports = {platformCheck};

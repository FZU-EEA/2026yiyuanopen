// Spec document content — sections, annotated scene, callouts, tables

const { useEffect } = React;

// ─── Annotated cruise scene (the reference layout) ────────────────
// Each annotation is positioned in the 1920×1080 coordinate space,
// then scaled with the scene.
function AnnotatedCruise() {
  // Positions are in SCALED coords (0.625 of 1920×1080 = 1200×675)
  const annos = [
    { n: 1, x: 80,   y: 28,  variant: ""        }, // top status
    { n: 2, x: 590,  y: 28,  variant: ""        }, // time
    { n: 3, x: 1080, y: 28,  variant: ""        }, // heading
    { n: 4, x: 460,  y: 130, variant: ""        }, // speed pill (left half)
    { n: 5, x: 730,  y: 130, variant: "hr"      }, // HR right half
    { n: 6, x: 280,  y: 380, variant: "nav"     }, // map
    { n: 7, x: 920,  y: 380, variant: "nav"     }, // turn cue
    { n: 8, x: 200,  y: 600, variant: ""        }, // lane bar L1
    { n: 9, x: 600,  y: 600, variant: ""        }, // lane bar L2
    { n: 10,x: 1000, y: 600, variant: ""        }, // lane bar L3
  ];

  return (
    <div className="scene-wrap">
      <div className="scene-frame">
        <div className="scaled">
          <SceneBarsClearV2 accent="#7BFF59" nav="#22D3EE" danger="#FF3B30" hrAccent="#FF59C7" />
        </div>
        {annos.map((a) => (
          <div key={a.n}
            className={"anno" + (a.variant ? " " + a.variant : "")}
            style={{ left: a.x, top: a.y }}>
            {a.n}
          </div>
        ))}
      </div>
      <div className="scene-caption">FIG 01 · CRUISE STATE · 1920×1080 SCALED 62.5%</div>
    </div>
  );
}

// ─── Threat scene ─────────────────────────────────────────────────
function ThreatScene() {
  return (
    <div className="scene-wrap">
      <div className="scene-frame">
        <div className="scaled">
          <SceneBarsAlertV2 accent="#7BFF59" nav="#22D3EE" danger="#FF3B30" hrAccent="#FF59C7" />
        </div>
      </div>
      <div className="scene-caption">FIG 02 · CRITICAL THREAT · BANNER REPLACES SPEED PILL · LANE 3 BAR BLINKS RED</div>
    </div>
  );
}

// ─── Callout for layout zones ─────────────────────────────────────
const layoutCallouts = [
  { n: 1, t: "Top status strip", s: "y:60, full-width", d: "Connectivity (BT/GPS/ANT+), battery, time + ride duration, heading. Dim by default; pills brighten when a sensor goes offline." },
  { n: 2, t: "Ride time + duration", s: "centered in strip", d: "Local 24-hour time on top, T+ duration · distance on a smaller line below. Tabular numerics — digits don't shift." },
  { n: 3, t: "Heading badge", s: "right end of strip", d: "Compass icon (with rotating needle) + 3-digit heading + cardinal letters (NE/SE/etc)." },
  { n: 4, t: "Speed (compact)", s: "top-center pill", d: "Velocity in km/h, 1 decimal. 82 px tall. Glow halo in primary accent.", variant: "" },
  { n: 5, t: "Heart rate", s: "right half of pill", d: "BPM + zone label. Pink/magenta to distinguish from primary accent. 64 px. Vertical divider separates from speed.", variant: "hr" },
  { n: 6, t: "Heading-up map", s: "bottom-left, 620×400", d: "Tile-grid map with rider arrow fixed at bottom-center, always pointing up. Route polyline in cyan, north indicator in upper-right.", variant: "nav" },
  { n: 7, t: "Next maneuver", s: "bottom-right, 620 min-width", d: "Large arrow + distance + street name. ETA + remaining-distance footer.", variant: "nav" },
  { n: 8, t: "Rear lane L1", s: "bottom, leftmost", d: "Left rear lane. Bar fills from right (rear) as a vehicle closes. Shows distance + closing speed." },
  { n: 9, t: "Rear lane L2", s: "bottom, center", d: "Center rear lane (rider's own lane). Most critical lane for tailgating detection." },
  { n: 10, t: "Rear lane L3", s: "bottom, rightmost", d: "Right rear lane. Color-coded TRACKED / CLOSING / CRITICAL." },
];

// ─── Main content tree ────────────────────────────────────────────
function Content() {
  return (
    <>
      {/* 01 Principles */}
      <section>
        <div className="sec-num">01 · Foundations</div>
        <h2>Design principles</h2>
        <p className="lead">Cycling AR introduces constraints rare in screen design: the rider is in motion, at risk, and cannot afford to refocus. Every decision below derives from that.</p>
        <div className="principles">
          <div className="principle">
            <div className="pnum">P · 01</div>
            <h4>Central FOV stays clear</h4>
            <p>A 640×360 zone at the optical center is never occupied by persistent UI. Only the threat banner and the active turn instruction may enter this zone — and only when triggered.</p>
          </div>
          <div className="principle">
            <div className="pnum">P · 02</div>
            <h4>Instant readability</h4>
            <p>Primary glyphs are ≥ 60 px tall. Numerals use tabular figures so values don't jitter. Glance time target: 200 ms per module.</p>
          </div>
          <div className="principle">
            <div className="pnum">P · 03</div>
            <h4>Ambient until needed</h4>
            <p>Modules sit at low luminance until something demands attention. Peripheral motion is reserved exclusively for critical threats — peripheral motion triggers reflexive head-turns and must be earned.</p>
          </div>
          <div className="principle">
            <div className="pnum">P · 04</div>
            <h4>Trust the system</h4>
            <p>An empty lane bar shows a scan-sweep animation to confirm the radar is alive. Failed sensors show "—", never disappear silently. The rider must always know the system's state.</p>
          </div>
          <div className="principle">
            <div className="pnum">P · 05</div>
            <h4>No decoration</h4>
            <p>Every element justifies its presence. No gradients-for-mood, no rounded corners-for-friendliness, no icons-for-fun. The aesthetic is tactical because the constraints are tactical.</p>
          </div>
          <div className="principle">
            <div className="pnum">P · 06</div>
            <h4>Sensor → display ≤ 100 ms</h4>
            <p>Threat detection must reach the rider's eye within 100 ms. Any animation that delays this is unacceptable. Render at 90 Hz; interpolate sensor data smoothly.</p>
          </div>
        </div>
      </section>

      {/* 02 Layout */}
      <section>
        <div className="sec-num">02 · Layout</div>
        <h2>Information architecture</h2>
        <p className="lead">The HUD divides into three regions: top strip (status & context), bottom-left/right (primary modules: map + turn), and the bottom edge (rear threat detection). The center is always clear.</p>

        <AnnotatedCruise />

        <div className="callouts">
          {layoutCallouts.map((c) => (
            <div key={c.n} className={"callout " + (c.variant || "")}>
              <div className="cnum">{c.n}</div>
              <div>
                <div className="ctitle">{c.t}</div>
                <div className="cspec">{c.s}</div>
                <div className="ctext">{c.d}</div>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* 03 Threat state */}
      <section>
        <div className="sec-num">03 · States</div>
        <h2>Threat-state escalation</h2>
        <p className="lead">Lane bars transition through three states as a vehicle approaches. At &lt; 40 m the system enters CRITICAL: a full-width threat banner appears in place of the speed pill, and the relevant lane bar blinks red.</p>

        <table>
          <thead>
            <tr><th>State</th><th>Distance</th><th>Bar color</th><th>Animation</th><th>Banner</th></tr>
          </thead>
          <tbody>
            <tr><td>EMPTY</td><td>—</td><td><span className="swatch" style={{background:"#7BFF5933"}} />outline only</td><td>scan-sweep 3.5 s</td><td>—</td></tr>
            <tr><td>TRACKED</td><td>≥ 90 m</td><td><span className="swatch" style={{background:"#7BFF59"}} />primary accent</td><td>—</td><td>—</td></tr>
            <tr><td>CLOSING</td><td>40–89 m</td><td><span className="swatch" style={{background:"#FFB020"}} />amber</td><td>glow halo</td><td>—</td></tr>
            <tr><td>CRITICAL</td><td>&lt; 40 m</td><td><span className="swatch" style={{background:"#FF3B30"}} />danger red</td><td>blink 0.7 s</td><td>full-width, top-center</td></tr>
          </tbody>
        </table>

        <h3>Critical state — example</h3>
        <ThreatScene />
        <p style={{marginTop: 24}}>
          When CRITICAL: SpeedHRCompact hides; threat banner takes its slot at <code>y: 170</code>, width <code>1300</code>. The critical lane bar blinks; non-critical lanes retain their normal state. Audio cue is 2× 800 Hz beeps repeating at 1 Hz until cleared.
        </p>
      </section>

      {/* 04 Colors */}
      <section>
        <div className="sec-num">04 · Color</div>
        <h2>Token palette</h2>
        <p className="lead">Six core hues. Engineers must use the tokens, not the literal hex — colors are subject to ambient-light scaling at runtime.</p>
        <div className="color-grid">
          {[
            { name: "accent.primary", hex: "#7BFF59", role: "Default UI accent. Status, peripheral data, lane bars in TRACKED state." },
            { name: "accent.nav",     hex: "#22D3EE", role: "Navigation and route lines. Turn cue. Map route polyline." },
            { name: "accent.hr",      hex: "#FF59C7", role: "Heart rate display. Pink/magenta — psychologically tied to pulse, distinct from primary." },
            { name: "state.warn",     hex: "#FFB020", role: "Closing-vehicle warning, 40–89 m proximity. Battery low." },
            { name: "state.danger",   hex: "#FF3B30", role: "Critical threat, < 40 m. Lane bar + threat banner." },
            { name: "bg.transparent", hex: "—",       role: "AR background — never opaque in production. Camera passthrough." },
          ].map((c) => (
            <div key={c.name} className="color-card">
              <div className="swatch-big" style={{ background: c.hex === "—" ? "#0a0d12" : c.hex }} />
              <div className="info">
                <div className="name">{c.name}</div>
                <div className="hex">{c.hex}</div>
                <div className="role">{c.role}</div>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* 05 Type */}
      <section>
        <div className="sec-num">05 · Typography</div>
        <h2>Type scale</h2>
        <p className="lead">All HUD text is <code>JetBrains Mono</code>. Monospace ensures numeric stability — digit width never shifts as values change. Every numeric display uses <code>font-variant-numeric: tabular-nums</code>.</p>

        <div style={{marginTop:32}}>
          {[
            { sz: "220px", weight: 300, text: "31.2", role: "display.xl · Velocity, full block (deprecated in V2)" },
            { sz: "130px", weight: 400, text: "240", role: "display.lg · Turn distance" },
            { sz: "82px",  weight: 400, text: "28.4", role: "display.sm · Velocity (compact pill)" },
            { sz: "68px",  weight: 700, text: "VEHICLE · LANE 3", role: "heading.lg · Threat banner title" },
            { sz: "52px",  weight: 500, text: "09:34", role: "heading.md · Top time" },
            { sz: "44px",  weight: 600, text: "L1", role: "label.lg · Lane number" },
            { sz: "30px",  weight: 600, text: "▲ 32", role: "body.lg · Closing speed indicator" },
            { sz: "20px",  weight: 600, text: "MAP", role: "body.sm · Section labels" },
          ].map((t,i) => (
            <div key={i} className="type-row">
              <div className="sz">{t.sz}</div>
              <div className="specimen" style={{ fontSize: t.sz, fontWeight: t.weight, lineHeight: 1.1, fontVariantNumeric: "tabular-nums" }}>{t.text}</div>
              <div className="role">{t.role}</div>
            </div>
          ))}
        </div>
      </section>

      {/* 06 Reference */}
      <section>
        <div className="sec-num">06 · Reference</div>
        <h2>Companion documents</h2>
        <table>
          <thead>
            <tr><th>File</th><th>Purpose</th></tr>
          </thead>
          <tbody>
            <tr>
              <td><a href="Design Tokens.md" style={{color:"var(--accent)"}}>Design Tokens.md</a></td>
              <td>All color / type / spacing / motion tokens, copy-pasteable.</td>
            </tr>
            <tr>
              <td><a href="Components.md" style={{color:"var(--accent)"}}>Components.md</a></td>
              <td>Component-level API: props, dimensions, per-component behavior.</td>
            </tr>
            <tr>
              <td><a href="Requirements.md" style={{color:"var(--accent)"}}>Requirements.md</a></td>
              <td>Functional & non-functional product requirements, use cases, edge cases.</td>
            </tr>
            <tr>
              <td><a href="Behavior.md" style={{color:"var(--accent)"}}>Behavior.md</a></td>
              <td>Runtime state machines, sensor contracts, animation tokens, audio cues.</td>
            </tr>
            <tr>
              <td><a href="README.md" style={{color:"var(--accent)"}}>README.md</a></td>
              <td>Package overview & quick-reference.</td>
            </tr>
            <tr>
              <td><a href="../AR Cycling HUD.html" style={{color:"var(--accent)"}}>../AR Cycling HUD.html</a></td>
              <td>Interactive design canvas with all variations and live previews.</td>
            </tr>
          </tbody>
        </table>
      </section>
    </>
  );
}

const root = ReactDOM.createRoot(document.getElementById("content"));
root.render(<Content />);

const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const code = fs.readFileSync(path.join(__dirname,"../custom_components/felicity_bms/frontend/felicity-bms-card.js"),"utf8");
const registry = new Map();
const context = vm.createContext({
  HTMLElement: class { attachShadow() { this.shadowRoot = {}; } },
  customElements: {get:tag=>registry.get(tag), define:(tag,klass)=>registry.set(tag,klass)},
  window: {},
});
vm.runInContext(code,context);
vm.runInContext(code,context); // Loading twice must not redefine the custom element.
const Card = registry.get("felicity-bms-card");
function battery(address, online=true, gateway_id="a") {
  return {state:"2026-12-16T19:15:00+00:00",attributes:{
    felicity_bms_card:true,gateway_id,address,online,voltage:28.430,soc:75,cycles:address===1?11:14,
    cells:[3.544,3.524,3.531,3.533,3.530,3.539,3.546,3.550],
    temperatures:[20.1,21.2,22.3,23.4],
  }};
}
function render(states,config={},locale="en") {
  const card = new Card();
  card.setConfig({type:"custom:felicity-bms-card",...config});
  card.hass = {states,locale:{language:locale},config:{time_zone:"Europe/Kyiv"}};
  return card;
}
test("auto discovery, 16 cells, 8 temperatures and precise voltage",()=>{
  const card = render({"sensor.b":battery(2),"sensor.a":battery(1)});
  const html=card.shadowRoot.innerHTML;
  assert.equal((html.match(/class="cell"/g)||[]).length,16);
  assert.equal((html.match(/class="temp"/g)||[]).length,8);
  assert.match(html,/28\.430/);
  assert.match(html,/3\.530/);
  assert.match(html,/21:15:00/);
  assert.ok(html.indexOf("Battery 1")<html.indexOf("Battery 2"));
  assert.equal(context.window.customCards.length,1);
});
test("offline hides stale readings and retains the last successful time",()=>{
  const card=render({"sensor.a":battery(1,false),"sensor.b":battery(2)});
  const html=card.shadowRoot.innerHTML;
  assert.equal((html.match(/28\.430/g)||[]).length,1);
  assert.equal((html.match(/21:15:00/g)||[]).length,2);
  assert.match(html,/Offline/);
  card.hass={states:{"sensor.a":battery(1,false),"sensor.b":{...battery(2),state:"unavailable"}},language:"en",config:{time_zone:"Europe/Kyiv"}};
  assert.doesNotMatch(card.shadowRoot.innerHTML,/28\.430/);
});
test("localized decimal precision, escaped title, null measurements",()=>{
  const b=battery(1);b.attributes.cells[0]=null;b.attributes.temperatures[0]=null;
  const card=render({"sensor.a":b,"sensor.b":battery(2)}, {title:"<script>unsafe</script>"},"ru");
  const html=card.shadowRoot.innerHTML;
  assert.match(html,/28,430/);assert.match(html,/&lt;script&gt;unsafe/);
  assert.match(html,/— °C/);assert.doesNotMatch(html,/<script>/);
});
test("multiple gateways require explicit selection; missing and invalid config",()=>{
  const states={"sensor.a":battery(1),"sensor.b":battery(2,true,"other")};
  assert.match(render(states).shadowRoot.innerHTML,/Multiple gateways/);
  assert.equal((render(states,{battery_1:"sensor.a",battery_2:"sensor.b"}).shadowRoot.innerHTML.match(/class="cell"/g)||[]).length,16);
  assert.throws(()=>render(states,{battery_1:"sensor.a"}));
  assert.throws(()=>render(states,{battery_1:"sensor.a",battery_2:"sensor.a"}));
});

function assertEmptyPanels(html) {
  assert.equal((html.match(/class="pack offline"/g)||[]).length,2);
  assert.equal((html.match(/class="voltage">—/g)||[]).length,2);
  assert.equal((html.match(/SOC<\/span>— %/g)||[]).length,2);
  assert.equal((html.match(/class="cell-value">—/g)||[]).length,16);
  assert.equal((html.match(/<strong>— °C<\/strong>/g)||[]).length,8);
  // Serial, cycles and last poll for each battery.
  assert.equal((html.match(/<strong>—<\/strong>/g)||[]).length,6);
  assert.doesNotMatch(html,/aria-valuenow=|NaN|undefined|No BMS data yet/);
}

test("cold start renders both empty panels before any BMS entities exist",()=>{
  const card = new Card();
  card.setConfig({type:"custom:felicity-bms-card"});
  assertEmptyPanels(card.shadowRoot.innerHTML);
  card.hass={language:"ru",states:{"sensor.other":{state:"123"}}};
  assertEmptyPanels(card.shadowRoot.innerHTML);
  assert.match(card.shadowRoot.innerHTML,/Аккумулятор 1.*Нет связи.*Аккумулятор 2.*Нет связи/s);
  assertEmptyPanels(render(undefined,{battery_1:"sensor.a",battery_2:"sensor.b"}).shadowRoot.innerHTML);
});

test("BMS 2 can arrive first, disappear and recover without changing slots",()=>{
  const card=render({});
  const a=battery(1), b=battery(2);
  card.hass={states:{"sensor.b":b}};
  const panels=card.shadowRoot.innerHTML.split('<section class="pack ').slice(1);
  assert.match(panels[0],/Battery 1.*Offline.*class="voltage">—/s);
  assert.match(panels[1],/Battery 2.*Online.*class="voltage">28\.430/s);
  card.hass={states:{"sensor.a":a,"sensor.b":b}};
  assert.equal((card.shadowRoot.innerHTML.match(/28\.430/g)||[]).length,2);
  card.hass={states:{"sensor.a":a}};
  assert.equal((card.shadowRoot.innerHTML.match(/28\.430/g)||[]).length,1);
  card.hass={states:{}};
  assertEmptyPanels(card.shadowRoot.innerHTML);
  b.attributes.soc=0;
  b.attributes.temperatures[0]=0;
  card.hass={states:{"sensor.b":b}};
  assert.match(card.shadowRoot.innerHTML,/Battery 2.*SOC<\/span>0 %.*0\.0 °C/s);
});

test("invalid poll state hides stale attributes and preserves non-default addresses",()=>{
  const a=battery(7), b=battery(12);
  a.state="unknown"; b.state="unavailable";
  const card=render({"sensor.a":a,"sensor.b":b});
  assertEmptyPanels(card.shadowRoot.innerHTML);
  card.hass={states:{}};
  assertEmptyPanels(card.shadowRoot.innerHTML);
  assert.match(card.shadowRoot.innerHTML,/Battery 7.*Battery 12/s);
});

test("a missing manual sensor does not duplicate the other battery's label",()=>{
  const card=render({"sensor.b":battery(2)},{battery_1:"sensor.b",battery_2:"sensor.a"});
  assert.match(card.shadowRoot.innerHTML,/Battery 2.*Online.*Battery 1.*Offline/s);
  card.hass={states:{"sensor.a":battery(1)}};
  assert.match(card.shadowRoot.innerHTML,/Battery 2.*Offline.*Battery 1.*Online/s);
});

test("individual cycle counters, true zero and missing/offline values",()=>{
  const a=battery(1),b=battery(2);
  let html=render({"sensor.a":a,"sensor.b":b}).shadowRoot.innerHTML;
  assert.match(html,/<span>Charge cycles<\/span><strong>11<\/strong>/);
  assert.match(html,/<span>Charge cycles<\/span><strong>14<\/strong>/);
  a.attributes.cycles=0;
  b.attributes.online=false;
  html=render({"sensor.a":a,"sensor.b":b},{}, "ru").shadowRoot.innerHTML;
  assert.match(html,/<span>Циклы зарядки<\/span><strong>0<\/strong>/);
  assert.match(html,/<span>Циклы зарядки<\/span><strong>—<\/strong>/);
  b.attributes.online=true;delete b.attributes.cycles;
  html=render({"sensor.a":a,"sensor.b":b}).shadowRoot.innerHTML;
  assert.match(html,/<span>Charge cycles<\/span><strong>—<\/strong>/);
});

test("serial and cycles stay paired by battery, including manual order and updates",()=>{
  const a=battery(1), b=battery(2);
  a.attributes.serial_number="001234567890123456";
  b.attributes.serial_number="99999999999999999999";
  const states={"sensor.a":a,"sensor.b":b};
  const card=render(states,{battery_1:"sensor.b",battery_2:"sensor.a"},"ru");
  const panels=card.shadowRoot.innerHTML.split('<section class="pack ').slice(1);
  assert.match(panels[0],/Аккумулятор 2.*Серийный номер<\/span><strong>99999999999999999999<\/strong>.*Циклы зарядки<\/span><strong>14<\/strong>/s);
  assert.match(panels[1],/Аккумулятор 1.*001234567890123456.*Циклы зарядки<\/span><strong>11<\/strong>/s);
  a.attributes.serial_number="001234567890123457";
  card.hass={states,language:"ru"};
  assert.match(card.shadowRoot.innerHTML,/001234567890123457/);
  b.attributes.online=false;
  card.hass={states,language:"uk"};
  assert.match(card.shadowRoot.innerHTML,/Серійний номер<\/span><strong>—<\/strong>/);
  assert.doesNotMatch(card.shadowRoot.innerHTML,/99999999999999999999/);
});

test("absent serial is a dash and serial text is escaped",()=>{
  const b=battery(2);
  b.attributes.serial_number="<b>unsafe</b>";
  const html=render({"sensor.a":battery(1),"sensor.b":b}).shadowRoot.innerHTML;
  assert.match(html,/Serial number<\/span><strong>—<\/strong>/);
  assert.match(html,/&lt;b&gt;unsafe&lt;\/b&gt;/);
  assert.doesNotMatch(html,/<b>unsafe/);
});

test("vertical layout, cell columns and proportional bars",()=>{
  const states={"sensor.a":battery(1),"sensor.b":battery(2)};
  const html=render(states,{layout:"vertical",columns:2,cell_bars:true}).shadowRoot.innerHTML;
  assert.match(html,/class="grid vertical"/);
  // 8 bars per battery; both fixtures share the same min (3.524) and max (3.550).
  assert.equal((html.match(/class="bar-track"/g)||[]).length,16);
  assert.equal((html.match(/bar-fill max/g)||[]).length,2);
  assert.equal((html.match(/bar-fill min/g)||[]).length,2);
  assert.equal((html.match(/bar-fill mid/g)||[]).length,12);
  assert.equal((html.match(/bar-fill max" style="height:100%"/g)||[]).length,2);
  assert.equal((html.match(/bar-fill min" style="height:50%"/g)||[]).length,2);
  // The middle of the relative scale: (3.546-3.524)/(3.550-3.524).
  assert.match(html,/bar-fill mid" style="height:92\.31%"/);
  assert.doesNotMatch(html,/class="case"|class="cell"|class="terminal-row"/);
  assert.match(html,/Red — highest cell/);
});

test("grid mode honors the columns option and defaults",()=>{
  const states={"sensor.a":battery(1),"sensor.b":battery(2)};
  for (const columns of [1,2,4]) {
    const html=render(states,{columns}).shadowRoot.innerHTML;
    assert.equal((html.match(new RegExp(`style="--case-cols:${columns}">`,"g"))||[]).length,2);
    assert.equal((html.match(/class="cell"/g)||[]).length,16);
    assert.doesNotMatch(html,/class="grid vertical"|class="bar-track"/);
  }
  assert.doesNotMatch(render(states).shadowRoot.innerHTML,/style="--case-cols:[12]">/);
});

test("bars: balanced cells, ties and offline batteries",()=>{
  const a=battery(1); a.attributes.cells=[3.4,3.4,3.4,3.4,3.4,3.4,3.4,3.4];
  let html=render({"sensor.a":a,"sensor.b":battery(2)},{cell_bars:true}).shadowRoot.innerHTML;
  const p1=html.split('<section class="pack ')[1];
  assert.doesNotMatch(p1,/bar-fill max|bar-fill min/);
  assert.equal((p1.match(/bar-fill mid/g)||[]).length,8);
  assert.equal((p1.match(/height:70%/g)||[]).length,8);
  const b=battery(2); b.attributes.cells=[3.55,3.52,3.55,3.53,3.53,3.53,3.53,3.53];
  b.attributes.online=false;
  html=render({"sensor.a":a,"sensor.b":b},{cell_bars:true}).shadowRoot.innerHTML;
  const p2=html.split('<section class="pack ')[2];
  assert.doesNotMatch(p2,/bar-fill (max|min|mid)/);
  assert.equal((p2.match(/height:0%/g)||[]).length,8);
  b.attributes.online=true;
  html=render({"sensor.a":a,"sensor.b":b},{cell_bars:true}).shadowRoot.innerHTML;
  const p2b=html.split('<section class="pack ')[2];
  assert.equal((p2b.match(/bar-fill max/g)||[]).length,2);
  assert.equal((p2b.match(/bar-fill min/g)||[]).length,1);
  assert.equal((p2b.match(/bar-fill mid/g)||[]).length,5);
});

test("invalid layout, columns and cell_bars values are rejected",()=>{
  const states={"sensor.a":battery(1),"sensor.b":battery(2)};
  assert.throws(()=>render(states,{layout:"diagonal"}));
  assert.throws(()=>render(states,{columns:3}));
  assert.throws(()=>render(states,{columns:"x"}));
  // Acceptable variants: numeric strings and truthy strings.
  assert.doesNotThrow(()=>render(states,{columns:"2",cell_bars:"true"}));
  const html=render(states,{columns:"2",cell_bars:"true"}).shadowRoot.innerHTML;
  assert.doesNotMatch(html,/style="--case-cols:2">/);
  assert.equal((html.match(/class="bar-track"/g)||[]).length,16);
});

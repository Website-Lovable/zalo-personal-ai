/* Trợ lý Zalo AI — admin UI (Phase 4). Plain JS, no build step.
 * Talks to the JWT API under /api/. All user data is inserted with textContent (no innerHTML),
 * so names and messages cannot inject markup. Real-time hints arrive over /ws/notifications/.
 * Entry point: the shared code and every page live in dashboard/js/*.js (loaded first by
 * app.html); this file only maps routes to pages and starts the app.
 */
"use strict";

const ROUTES = [
  [/^#\/?$/, viewDashboard],
  [/^#\/work(?:\?tab=(\w+))?$/, viewWork],
  [/^#\/approvals$/, viewApprovals],
  [/^#\/conversations(?:\?view=(\w+))?$/, viewConversations],
  [/^#\/conversations\/(\d+)$/, viewConversation],
  [/^#\/owner-sends$/, viewOwnerSends],
  [/^#\/contacts(?:\?tab=(\w+))?$/, viewContacts],
  [/^#\/contact-groups\/(\d+)$/, viewContactGroup],
  [/^#\/leads(?:\?tab=(\w+))?$/, viewLeads],
  [/^#\/library(?:\?tab=(\w+))?$/, viewLibrary],
  [/^#\/knowledge(?:\?tab=(\w+))?$/, viewKnowledge],
  [/^#\/search$/, viewSearch],
  [/^#\/contacts\/(\d+)$/, viewContact],
  [/^#\/channels(?:\?.*)?$/, viewChannels],
  [/^#\/channels\/connect$/, () => viewChannelConnect(null)],
  [/^#\/channels\/(\d+)\/connect$/, viewChannelConnect],
  [/^#\/groups$/, viewGroups],
  [/^#\/analytics$/, viewAnalytics],
  [/^#\/more$/, viewMore],
  [/^#\/settings$/, viewSettings],
  [/^#\/settings\/ai(?:\?tab=(\w+))?$/, viewSettingsAI],
  [/^#\/settings\/rules$/, viewSettingsRules],
  [/^#\/settings\/leads$/, viewLeadDelivery],
  [/^#\/settings\/aiva$/, viewSettingsAIVA],
  [/^#\/settings\/account$/, viewSettingsAccount],
  [/^#\/plan$/, viewPlan],
  [/^#\/affiliate$/, viewAffiliate],
  [/^#\/settings\/staff$/, viewSettingsStaff],
  [/^#\/settings\/audit$/, viewSettingsAudit],
  [/^#\/settings\/kpi(?:\?week=(\d{4}-\d{2}-\d{2}))?$/, viewSettingsKPI],
  [/^#\/operator$/, viewOperator],
  [/^#\/operator\/health$/, viewOperatorHealth],
  [/^#\/operator\/money$/, viewOperatorMoney],
  [/^#\/operator\/plans$/, viewOperatorPlans],
  [/^#\/operator\/monitor(?:\?q=([^&]*))?$/, viewOperatorMonitor],
  [/^#\/health$/, viewHealth],
  [/^#\/settings\/alerts$/, viewSettingsAlerts],
  [/^#\/start(?:\?step=(\d))?$/, viewStart],
  [/^#\/help\/terms(?:\?q=([^&]*))?$/, viewGlossary],
  [/^#\/operator\/tenants\/(\d+)\/skills$/, viewOperatorSkills],
  [/^#\/invite\/([0-9a-f-]{36})$/, viewAcceptInvite],
  [/^#\/forgot-password$/, viewForgotPassword],
  [/^#\/reset-password\/([A-Za-z0-9_-]{1,64})\/([A-Za-z0-9-]{1,128})$/, viewResetPassword],
  [/^#\/pricing$/, viewPricing],
  [/^#\/checkout\/(pro|enterprise)$/, viewCheckout],
  [/^#\/billing\/result\/([A-Za-z0-9]{1,40})$/, viewBillingResult],
  [/^#\/verify-email\/([A-Za-z0-9_:-]{10,400})$/, viewVerifyEmail],
];
// Pages that work without being logged in.
const PUBLIC_ROUTES = [
  [/^#\/pricing$/, viewPricing],
  [/^#\/register(?:\?plan=(\w+))?$/, viewRegister],
  [/^#\/verify-email\/([A-Za-z0-9_:-]{10,400})$/, viewVerifyEmail],
  [/^#\/forgot-password$/, viewForgotPassword],
  [/^#\/reset-password\/([A-Za-z0-9_-]{1,64})\/([A-Za-z0-9-]{1,128})$/, viewResetPassword],
  [/^#\/invite\/([0-9a-f-]{36})$/, viewAcceptInvite],
];
function publicRoute() {
  for (const [re, view] of PUBLIC_ROUTES) {
    const m = (location.hash || "").match(re);
    if (m) { window.scrollTo(0, 0); view(...m.slice(1)); return true; }
  }
  return false;
}
// Pages a role may not open even by typing the address (the menu already hides them).
const ROUTE_MIN = [
  [/^#\/(channels\/|health|start)/, "admin"], [/^#\/settings\/(staff|audit|alerts)/, "admin"], [/^#\/settings\/kpi/, "owner"],
  [/^#\/(groups|analytics)/, "team_lead"], [/^#\/leads/, "staff"],
];
// A visitor who clicked "buy Pro" on the sales site lands on #/checkout/pro while logged out.
// The hash survives the login, so say what the login is for instead of showing a bare form
// (UI review 29/12).
function loginNotice() {
  const m = (location.hash || "").match(/^#\/checkout\/(pro|enterprise)$/);
  if (!m) return "";
  const name = (typeof TIER_NAME !== "undefined" && TIER_NAME[m[1]]) || m[1];
  return "Đăng nhập để mua gói " + name + ". Chưa có tài khoản? Bấm Đăng ký bên dưới, kích hoạt email, rồi vào Gói và thanh toán.";
}
function route() {
  if (!state.me) return publicRoute() || viewLogin("", loginNotice());
  const hash = location.hash || "#/";
  const min = ROUTE_MIN.find(([re]) => re.test(hash));
  if ((min && !can(min[1])) || (/^#\/operator/.test(hash) && !state.me.is_staff)) {
    current = null;
    mount(shell("Không có quyền", errorBox({ status: 403, data: null })));
    return undefined;
  }
  for (const [re, view] of ROUTES) {
    const m = hash.match(re);
    if (m) { window.scrollTo(0, 0); return view(...m.slice(1)); }
  }
  location.hash = "#/";
}
function render() { route(); }

async function boot() {
  try {
    state.me = await api("/api/auth/me/");
    let stats;
    [state.tenant, stats] = await Promise.all([api("/api/tenant/"), api("/api/dashboard/stats/")]);
    setStats(stats);
    state.affiliateOn = await affiliateTerms().then((t) => !!t.enabled).catch(() => false);
  } catch (e) {
    state.me = null;
    if (e.status === 401 && publicRoute()) return;
    return viewLogin(e.status === 401 ? "" : "Không kết nối được máy chủ: " + e.message);
  }
  route();
  connectWS();
}

window.addEventListener("hashchange", route);
if (state.refresh) boot(); else route();

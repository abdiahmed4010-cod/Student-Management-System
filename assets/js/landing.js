/**
 * MADARASATUL AL-IMAAM — Official School Website Landing Page
 * Brand: AL-IMAAMA
 * 
 * Multilingual Public Institutional Portal:
 * - Supports English (en), Somali (so), Arabic (ar with RTL)
 * - Interactive language switcher in sticky header and mobile drawer
 * - Hero banner with authentic school crest & institutional quick facts
 * - About the institution, Mission, Vision, and Core Educational Values
 * - Why Choose Us pillars based on institutional facts
 * - School Gallery: Genuine official crest showcase
 * - Contact details: Verified telephone (063-4129440) and Hargeisa campus location
 * - Comprehensive institutional footer
 */

import { Components, escapeHtml, sanitizeUrl } from './components.js';
import { Data } from './data.js';
import { Auth } from './auth.js';
import { API } from './api.js';
import { I18n } from './i18n.js';

export const LandingView = {
  render(container) {
    const isRtl = I18n.isRTL();
    const currentLang = I18n.getLanguage();
    const availableLangs = I18n.getAvailableLanguages();

    const settings = Data.getSettings() || {};
    const institutionName = settings.institutionName || 'MADARASATUL AL-IMAAM';
    const address = settings.address || 'Hargeisa, Somaliland';
    const phone = settings.contactPhone || '063-4129440';
    const academicYear = settings.academicYear || '2026-2027';
    const currentTerm = settings.currentTerm || 'Term 1';
    
    // Check if an authoritative non-demo email exists; never display demo emails on public site
    const rawEmail = (settings.contactEmail || '').trim();
    const isDemoEmail = /demo/i.test(rawEmail) || /admin@alimaama/i.test(rawEmail);
    const publicEmail = !isDemoEmail && rawEmail ? rawEmail : null;

    const classes = Data.getClasses() || [];
    const subjects = Data.getSubjects() || [];
    const teachers = Data.getTeachers() || [];
    const isAuthed = Auth.isAuthenticated() && API.hasToken();
    const currentUser = isAuthed ? Auth.getCurrentUser() : null;

    // Distinct subjects across school
    const subjectNames = [...new Set(subjects.map(s => s.name))];
    const arrowIcon = isRtl ? 'arrow-left' : 'arrow-right';
    const safeTelHref = sanitizeUrl(`tel:${String(phone).replace(/\s+/g, '')}`, ['tel:']);
    const safeMailtoHref = publicEmail ? sanitizeUrl(`mailto:${publicEmail}`, ['mailto:']) : null;

    container.innerHTML = `
      <div id="landing-page-root" class="min-h-screen bg-slate-50 text-slate-900 font-sans antialiased selection:bg-amber-100 selection:text-blue-900 ${isRtl ? 'font-cairo' : ''}" dir="${isRtl ? 'rtl' : 'ltr'}">
        
        <!-- ============================================================
             TOP INSTITUTIONAL TICKER / INFO BAR
             ============================================================ -->
        <div class="bg-blue-950 text-slate-200 text-[11px] sm:text-xs py-2 px-4 sm:px-6 lg:px-8 border-b border-blue-900/60">
          <div class="max-w-7xl mx-auto flex items-center justify-between gap-2">
            <div class="flex items-center gap-4 sm:gap-6 flex-wrap">
              <span class="inline-flex items-center gap-1.5 font-medium text-slate-300">
                ${Components.icon('map-pin', 'w-3.5 h-3.5 text-amber-400')}
                <span>${escapeHtml(I18n.t('landing.location', address))}</span>
              </span>
              <span class="inline-flex items-center gap-1.5 font-medium text-slate-300">
                ${Components.icon('phone', 'w-3.5 h-3.5 text-amber-400')}
                <a href="${escapeHtml(safeTelHref)}" class="hover:text-amber-300 transition-colors">${escapeHtml(phone)}</a>
              </span>
            </div>

            <div class="flex items-center gap-3 ml-auto text-[11px]">
              ${isAuthed ? `
                <a href="#dashboard" class="text-amber-300 hover:text-white font-semibold underline underline-offset-2 flex items-center gap-1">
                  ${Components.icon('user', 'w-3 h-3')}
                  <span>${escapeHtml(I18n.t('landing.dashboard', 'Dashboard'))} (${escapeHtml(currentUser?.fullName || 'Active')})</span>
                </a>
              ` : `
                <a href="#login" class="text-amber-300 hover:text-white font-semibold flex items-center gap-1 transition-colors">
                  ${Components.icon('lock', 'w-3 h-3')}
                  <span>${I18n.t('landing.staffPortal', 'Staff Portal')}</span>
                </a>
              `}
            </div>
          </div>
        </div>

        <!-- ============================================================
             STICKY MAIN NAVIGATION
             ============================================================ -->
        <header id="landing-header" class="sticky top-0 z-40 bg-white/95 backdrop-blur-md border-b border-slate-200/90 shadow-xs transition-all">
          <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
            <div class="flex items-center justify-between h-20">
              
              <!-- Brand Identity -->
              <a href="#" class="flex items-center gap-2.5 xl:gap-3 group focus:outline-none shrink-0">
                ${Components.getLogoHtml('w-11 h-11 sm:w-12 sm:h-12 transition-transform group-hover:scale-105')}
                <div class="leading-tight">
                  <span class="block text-sm sm:text-base xl:text-lg font-extrabold text-blue-950 tracking-tight whitespace-nowrap">
                    ${escapeHtml(institutionName)}
                  </span>
                  <span class="block text-[10px] xl:text-[11px] font-bold text-amber-600 tracking-wider uppercase whitespace-nowrap">
                    ${I18n.t('landing.brandSub', 'AL-IMAAMA · School & Academic System')}
                  </span>
                </div>
              </a>

              <!-- Desktop Nav Links -->
              <nav class="hidden lg:flex items-center gap-0.5 xl:gap-1.5 text-xs font-semibold text-slate-700 shrink-0">
                <a href="#top" class="px-2 xl:px-2.5 py-1.5 rounded-lg hover:text-blue-900 hover:bg-slate-100 transition-colors whitespace-nowrap">${I18n.t('landing.nav.home', 'Home')}</a>
                <a href="#about" class="px-2 xl:px-2.5 py-1.5 rounded-lg hover:text-blue-900 hover:bg-slate-100 transition-colors whitespace-nowrap">${I18n.t('landing.nav.about', 'About Us')}</a>
                <a href="#why-us" class="px-2 xl:px-2.5 py-1.5 rounded-lg hover:text-blue-900 hover:bg-slate-100 transition-colors whitespace-nowrap">${I18n.t('landing.nav.whyUs', 'Why Choose Us')}</a>
                <a href="#gallery" class="px-2 xl:px-2.5 py-1.5 rounded-lg hover:text-blue-900 hover:bg-slate-100 transition-colors whitespace-nowrap">${I18n.t('landing.nav.gallery', 'Gallery')}</a>
                <a href="#contact" class="px-2 xl:px-2.5 py-1.5 rounded-lg hover:text-blue-900 hover:bg-slate-100 transition-colors whitespace-nowrap">${I18n.t('landing.nav.contact', 'Contact')}</a>
              </nav>

              <!-- Header Action Buttons & Language Switcher -->
              <div class="hidden sm:flex items-center gap-2 shrink-0">
                <!-- Compact Language Selector Dropdown -->
                <div class="relative shrink-0" id="landing-lang-container">
                  <button 
                    id="landing-lang-menu-btn" 
                    type="button"
                    class="flex items-center gap-1.5 px-2.5 py-1.5 bg-slate-100 hover:bg-slate-200 border border-slate-200 rounded-xl text-xs font-semibold text-blue-950 transition-colors whitespace-nowrap"
                    title="${escapeHtml(I18n.t('landing.nav.switchLanguage', 'Language'))}"
                  >
                    <span class="text-blue-700">${Components.icon('globe', 'w-3.5 h-3.5')}</span>
                    <span class="font-bold font-mono uppercase">${escapeHtml(currentLang)}</span>
                    <span class="text-slate-400">${Components.icon('chevron-down', 'w-3 h-3')}</span>
                  </button>

                  <div 
                    id="landing-lang-dropdown" 
                    class="hidden absolute ${isRtl ? 'left-0' : 'right-0'} mt-1.5 w-36 bg-white border border-slate-200 rounded-xl shadow-lg py-1 z-50 text-xs font-medium"
                  >
                    ${availableLangs.map(l => `
                      <button 
                        type="button"
                        class="landing-lang-option w-full text-start px-3 py-2 flex items-center justify-between hover:bg-slate-50 transition-colors ${currentLang === l.code ? 'text-blue-700 font-bold bg-blue-50/60' : 'text-slate-700'}"
                        data-lang="${escapeHtml(l.code)}"
                      >
                        <span>${escapeHtml(l.label)}</span>
                        <span class="text-[10px] font-mono px-1 py-0.5 rounded ${currentLang === l.code ? 'bg-blue-100 text-blue-800' : 'bg-slate-100 text-slate-500'}">${escapeHtml(l.short)}</span>
                      </button>
                    `).join('')}
                  </div>
                </div>

                <a href="#contact" class="hidden 2xl:inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold text-blue-900 bg-blue-50 hover:bg-blue-100 border border-blue-200 rounded-xl transition-colors whitespace-nowrap">
                  ${Components.icon('phone', 'w-3.5 h-3.5 text-blue-700')}
                  <span>${I18n.t('landing.contactDesk', 'Contact Desk')}</span>
                </a>
                <a href="#login" class="inline-flex items-center gap-1.5 px-3.5 py-1.5 text-xs font-bold text-white bg-blue-900 hover:bg-blue-800 rounded-xl shadow-xs transition-colors whitespace-nowrap">
                  ${Components.icon('lock', 'w-3.5 h-3.5 text-amber-300')}
                  <span>${I18n.t('landing.staffPortal', 'Staff Portal')}</span>
                </a>
              </div>

              <!-- Mobile Hamburger Toggle -->
              <div class="flex items-center gap-2 lg:hidden">
                <button 
                  id="landing-mobile-menu-btn" 
                  type="button" 
                  aria-label="Toggle navigation menu" 
                  class="p-2 text-slate-700 hover:text-blue-950 hover:bg-slate-100 rounded-lg focus:outline-none"
                >
                  ${Components.icon('menu', 'w-6 h-6')}
                </button>
              </div>

            </div>
          </div>

          <!-- Mobile Dropdown Menu -->
          <div id="landing-mobile-menu" class="hidden lg:hidden border-t border-slate-200 bg-white px-4 pt-3 pb-6 space-y-2 shadow-lg">
            <a href="#top" class="mobile-nav-link block px-3 py-2 text-sm font-semibold text-slate-800 hover:bg-blue-50 hover:text-blue-900 rounded-lg">${I18n.t('landing.nav.home', 'Home')}</a>
            <a href="#about" class="mobile-nav-link block px-3 py-2 text-sm font-semibold text-slate-800 hover:bg-blue-50 hover:text-blue-900 rounded-lg">${I18n.t('landing.nav.about', 'About Us')}</a>
            <a href="#why-us" class="mobile-nav-link block px-3 py-2 text-sm font-semibold text-slate-800 hover:bg-blue-50 hover:text-blue-900 rounded-lg">${I18n.t('landing.nav.whyUs', 'Why Choose Us')}</a>
            <a href="#gallery" class="mobile-nav-link block px-3 py-2 text-sm font-semibold text-slate-800 hover:bg-blue-50 hover:text-blue-900 rounded-lg">${I18n.t('landing.nav.gallery', 'School Gallery')}</a>
            <a href="#contact" class="mobile-nav-link block px-3 py-2 text-sm font-semibold text-slate-800 hover:bg-blue-50 hover:text-blue-900 rounded-lg">${I18n.t('landing.nav.contact', 'Contact & Location')}</a>
            
            <!-- Mobile Language Switcher Row -->
            <div class="py-2.5 border-t border-slate-100">
              <span class="block text-[11px] font-bold text-slate-500 uppercase tracking-wider mb-2 px-3">
                ${I18n.t('landing.nav.switchLanguage', 'Language')}
              </span>
              <div class="grid grid-cols-3 gap-1.5 px-3">
                ${availableLangs.map(l => `
                  <button
                    type="button"
                    class="landing-mobile-lang-btn py-1.5 px-2 rounded-lg text-xs font-semibold text-center transition-colors ${currentLang === l.code ? 'bg-blue-900 text-white shadow-xs' : 'bg-slate-100 text-slate-700 hover:bg-slate-200'}"
                    data-lang="${escapeHtml(l.code)}"
                  >
                    ${escapeHtml(l.label)}
                  </button>
                `).join('')}
              </div>
            </div>

            <div class="pt-2 border-t border-slate-200 flex flex-col gap-2">
              <a href="${escapeHtml(safeTelHref)}" class="mobile-nav-link flex items-center justify-center gap-2 w-full py-2.5 text-xs font-bold text-blue-900 bg-blue-50 border border-blue-200 rounded-xl">
                ${Components.icon('phone', 'w-4 h-4')}
                <span>${escapeHtml(I18n.t('landing.nav.callAdmin', 'Call Administration'))} (${escapeHtml(phone)})</span>
              </a>
              <a href="#login" class="mobile-nav-link flex items-center justify-center gap-2 w-full py-2.5 text-xs font-bold text-white bg-blue-900 rounded-xl">
                ${Components.icon('lock', 'w-4 h-4 text-amber-300')}
                <span>${I18n.t('landing.nav.staffSignIn', 'Staff & Teacher Sign In')}</span>
              </a>
            </div>
          </div>
        </header>

        <!-- ============================================================
             SECTION 2: HERO BANNER
             ============================================================ -->
        <section id="top" class="relative bg-gradient-to-b from-blue-950 via-blue-900 to-blue-950 text-white overflow-hidden py-16 sm:py-24 lg:py-28 border-b-4 border-amber-500">
          
          <div class="absolute inset-0 opacity-10 pointer-events-none" style="background-image: radial-gradient(#D4A017 1px, transparent 1px); background-size: 24px 24px;"></div>
          <div class="absolute -top-24 -right-24 w-96 h-96 bg-blue-600/20 rounded-full blur-3xl pointer-events-none"></div>
          <div class="absolute -bottom-24 -left-24 w-96 h-96 bg-amber-500/10 rounded-full blur-3xl pointer-events-none"></div>

          <div class="relative max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
            <div class="grid grid-cols-1 lg:grid-cols-12 gap-10 items-center">
              
              <!-- Left Hero Content -->
              <div class="lg:col-span-7 space-y-6 text-center lg:text-start">
                
                <!-- Institutional Badge -->
                <div class="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-blue-900/90 border border-amber-400/50 text-amber-300 text-xs font-bold shadow-sm">
                  ${Components.icon('award', 'w-4 h-4 text-amber-400')}
                  <span>${I18n.t('landing.hero.badge')}</span>
                </div>

                <!-- Main Headline -->
                <h1 class="text-3xl sm:text-4xl lg:text-5xl font-extrabold tracking-tight leading-tight text-white">
                  ${I18n.t('landing.hero.titlePart1')} <span class="text-amber-400">${I18n.t('landing.hero.titleHighlight')}</span> ${I18n.t('landing.hero.titlePart2')}
                </h1>

                <!-- Institution Introduction -->
                <p class="text-base sm:text-lg text-blue-100 font-medium max-w-2xl mx-auto lg:mx-0 leading-relaxed">
                  ${escapeHtml(I18n.t('landing.hero.intro', { institutionName }))}
                </p>

                <!-- Action Buttons -->
                <div class="flex flex-wrap items-center justify-center lg:justify-start gap-3 pt-2">
                  <a href="#about" class="inline-flex items-center gap-2 px-5 py-3 text-sm font-bold text-blue-950 bg-amber-400 hover:bg-amber-300 rounded-xl shadow-md transition-all transform hover:-translate-y-0.5">
                    <span>${I18n.t('landing.hero.exploreSchool')}</span>
                    ${Components.icon(arrowIcon, 'w-4 h-4')}
                  </a>
                  <a href="#contact" class="inline-flex items-center gap-2 px-5 py-3 text-sm font-bold text-white bg-blue-800/80 hover:bg-blue-800 border border-blue-600 rounded-xl transition-all">
                    ${Components.icon('phone', 'w-4 h-4 text-amber-300')}
                    <span>${I18n.t('landing.hero.contactAdmin')}</span>
                  </a>
                  <a href="#login" class="inline-flex items-center gap-2 px-4 py-3 text-xs font-semibold text-slate-300 hover:text-white transition-colors">
                    ${Components.icon('lock', 'w-3.5 h-3.5 text-slate-400')}
                    <span>${I18n.t('landing.hero.staffPortalCta')}</span>
                  </a>
                </div>

                <!-- Quick Facts Row: Truthfully Bound to Verified Database Counts -->
                <div class="pt-6 border-t border-blue-800/60 grid grid-cols-3 gap-4 text-center lg:text-start">
                  <div>
                    <span class="block text-2xl sm:text-3xl font-extrabold text-amber-400">${classes.length}</span>
                    <span class="block text-[11px] sm:text-xs text-blue-200 uppercase tracking-wider font-semibold">${I18n.t('landing.hero.activeClasses')}</span>
                  </div>
                  <div>
                    <span class="block text-2xl sm:text-3xl font-extrabold text-amber-400">${subjectNames.length}</span>
                    <span class="block text-[11px] sm:text-xs text-blue-200 uppercase tracking-wider font-semibold">${I18n.t('landing.hero.registeredSubjects')}</span>
                  </div>
                  <div>
                    <span class="block text-2xl sm:text-3xl font-extrabold text-amber-400">${teachers.length}</span>
                    <span class="block text-[11px] sm:text-xs text-blue-200 uppercase tracking-wider font-semibold">${I18n.t('landing.hero.facultyMembers')}</span>
                  </div>
                </div>

              </div>

              <!-- Right Hero Visual Card -->
              <div class="lg:col-span-5 flex justify-center">
                <div class="w-full max-w-md bg-white/10 backdrop-blur-md border border-white/20 p-6 sm:p-8 rounded-3xl shadow-2xl relative overflow-hidden text-center">
                  
                  <div class="mx-auto w-28 h-28 sm:w-32 sm:h-32 mb-4 relative flex items-center justify-center">
                    <div class="absolute inset-0 rounded-full bg-amber-400/20 animate-pulse"></div>
                    <img 
                      src="${Components.OFFICIAL_LOGO_SRC}" 
                      alt="${escapeHtml(institutionName)} Official Crest" 
                      class="w-24 h-24 sm:w-28 sm:h-28 rounded-full border-2 border-amber-400 p-1 shadow-lg relative z-10 bg-white"
                    />
                  </div>

                  <h3 class="text-xl font-bold text-white tracking-tight">${escapeHtml(institutionName)}</h3>
                  <p class="text-xs font-bold text-amber-300 tracking-wider uppercase mt-0.5">${I18n.t('landing.hero.sealTitle')}</p>
                  <p class="text-xs text-blue-200 mt-2 font-medium">${escapeHtml(I18n.t('landing.location', address))}</p>

                  <div class="mt-6 pt-5 border-t border-white/10 space-y-2.5 text-start text-xs text-blue-100">
                    <div class="flex items-center justify-between p-2 rounded-lg bg-blue-950/40 border border-white/5">
                      <span class="flex items-center gap-2">
                        ${Components.icon('calendar', 'w-3.5 h-3.5 text-amber-400')}
                        <span>${I18n.t('landing.hero.session')}</span>
                      </span>
                      <strong class="text-white font-semibold">${escapeHtml(academicYear)}</strong>
                    </div>
                    <div class="flex items-center justify-between p-2 rounded-lg bg-blue-950/40 border border-white/5">
                      <span class="flex items-center gap-2">
                        ${Components.icon('clock', 'w-3.5 h-3.5 text-amber-400')}
                        <span>${I18n.t('landing.hero.cycle')}</span>
                      </span>
                      <strong class="text-emerald-400 font-semibold">${escapeHtml(currentTerm)}</strong>
                    </div>
                    <div class="flex items-center justify-between p-2 rounded-lg bg-blue-950/40 border border-white/5">
                      <span class="flex items-center gap-2">
                        ${Components.icon('award', 'w-3.5 h-3.5 text-amber-400')}
                        <span>${I18n.t('landing.hero.curriculum')}</span>
                      </span>
                      <strong class="text-amber-300 font-semibold">${I18n.t('landing.hero.curriculumVal')}</strong>
                    </div>
                  </div>

                  <div class="mt-6">
                    <a href="#about" class="text-xs font-semibold text-amber-300 hover:text-white inline-flex items-center gap-1">
                      <span>${I18n.t('landing.hero.learnMore')}</span>
                      ${Components.icon(arrowIcon, 'w-3.5 h-3.5')}
                    </a>
                  </div>

                </div>
              </div>

            </div>
          </div>
        </section>

        <!-- ============================================================
             SECTION 3: ABOUT OUR SCHOOL
             ============================================================ -->
        <section id="about" class="py-16 sm:py-24 bg-white border-b border-slate-200">
          <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
            
            <div class="text-center max-w-3xl mx-auto mb-14">
              <span class="inline-flex items-center gap-1.5 text-xs font-bold text-amber-600 uppercase tracking-widest bg-amber-50 border border-amber-200/80 px-3 py-1 rounded-full">
                ${Components.icon('school', 'w-3.5 h-3.5 text-amber-600')}
                <span>${I18n.t('landing.about.badge')}</span>
              </span>
              <h2 class="text-2xl sm:text-3xl lg:text-4xl font-extrabold text-blue-950 mt-3 tracking-tight">
                ${I18n.t('landing.about.title')}
              </h2>
              <p class="text-sm sm:text-base text-slate-600 mt-3 leading-relaxed">
                ${I18n.t('landing.about.subtitle')}
              </p>
            </div>

            <div class="grid grid-cols-1 md:grid-cols-3 gap-8">
              
              <!-- Mission Card -->
              <div class="p-6 sm:p-7 rounded-2xl bg-slate-50 border border-slate-200 hover:border-blue-300 transition-all shadow-xs flex flex-col justify-between">
                <div>
                  <div class="w-12 h-12 rounded-xl bg-blue-900 text-amber-400 flex items-center justify-center mb-5 shadow-xs">
                    ${Components.icon('compass', 'w-6 h-6')}
                  </div>
                  <h3 class="text-lg font-bold text-blue-950 mb-2">${I18n.t('landing.about.missionTitle')}</h3>
                  <p class="text-xs sm:text-sm text-slate-600 leading-relaxed">
                    ${I18n.t('landing.about.missionDesc')}
                  </p>
                </div>
                <div class="mt-6 pt-4 border-t border-slate-200/70 text-[11px] font-semibold text-blue-900">
                  ${I18n.t('landing.about.missionFoot')}
                </div>
              </div>

              <!-- Vision Card -->
              <div class="p-6 sm:p-7 rounded-2xl bg-slate-50 border border-slate-200 hover:border-blue-300 transition-all shadow-xs flex flex-col justify-between">
                <div>
                  <div class="w-12 h-12 rounded-xl bg-blue-900 text-amber-400 flex items-center justify-center mb-5 shadow-xs">
                    ${Components.icon('eye', 'w-6 h-6')}
                  </div>
                  <h3 class="text-lg font-bold text-blue-950 mb-2">${I18n.t('landing.about.visionTitle')}</h3>
                  <p class="text-xs sm:text-sm text-slate-600 leading-relaxed">
                    ${I18n.t('landing.about.visionDesc')}
                  </p>
                </div>
                <div class="mt-6 pt-4 border-t border-slate-200/70 text-[11px] font-semibold text-blue-900">
                  ${I18n.t('landing.about.visionFoot')}
                </div>
              </div>

              <!-- Values Card -->
              <div class="p-6 sm:p-7 rounded-2xl bg-slate-50 border border-slate-200 hover:border-blue-300 transition-all shadow-xs flex flex-col justify-between">
                <div>
                  <div class="w-12 h-12 rounded-xl bg-blue-900 text-amber-400 flex items-center justify-center mb-5 shadow-xs">
                    ${Components.icon('shield-check', 'w-6 h-6')}
                  </div>
                  <h3 class="text-lg font-bold text-blue-950 mb-2">${I18n.t('landing.about.valuesTitle')}</h3>
                  <ul class="space-y-2 text-xs sm:text-sm text-slate-600">
                    <li class="flex items-start gap-2">
                      <span class="text-emerald-600 font-bold shrink-0">✓</span>
                      <span><strong>${I18n.t('landing.about.imanTitle')}</strong> ${I18n.t('landing.about.imanDesc')}</span>
                    </li>
                    <li class="flex items-start gap-2">
                      <span class="text-emerald-600 font-bold shrink-0">✓</span>
                      <span><strong>${I18n.t('landing.about.ilmTitle')}</strong> ${I18n.t('landing.about.ilmDesc')}</span>
                    </li>
                    <li class="flex items-start gap-2">
                      <span class="text-emerald-600 font-bold shrink-0">✓</span>
                      <span><strong>${I18n.t('landing.about.adabTitle')}</strong> ${I18n.t('landing.about.adabDesc')}</span>
                    </li>
                    <li class="flex items-start gap-2">
                      <span class="text-emerald-600 font-bold shrink-0">✓</span>
                      <span><strong>${I18n.t('landing.about.commTitle')}</strong> ${I18n.t('landing.about.commDesc')}</span>
                    </li>
                  </ul>
                </div>
                <div class="mt-6 pt-4 border-t border-slate-200/70 text-[11px] font-semibold text-blue-900">
                  ${I18n.t('landing.about.valuesFoot')}
                </div>
              </div>

            </div>

            <!-- Institutional Archive Note -->
            <div class="mt-10 p-4 rounded-xl bg-blue-50/60 border border-blue-200/80 text-xs text-blue-900 flex items-start gap-3">
              ${Components.icon('info', 'w-4 h-4 text-blue-600 shrink-0 mt-0.5')}
              <div>
                <strong class="font-semibold">${I18n.t('landing.about.archiveNotice')}</strong>
                <span class="text-slate-700 ml-1">
                  ${I18n.t('landing.about.archiveDesc')}
                </span>
              </div>
            </div>

          </div>
        </section>

        <!-- ============================================================
             SECTION 4: WHY CHOOSE US
             ============================================================ -->
        <section id="why-us" class="py-16 sm:py-24 bg-slate-50 border-b border-slate-200">
          <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
            
            <div class="text-center max-w-3xl mx-auto mb-14">
              <span class="inline-flex items-center gap-1.5 text-xs font-bold text-emerald-700 uppercase tracking-widest bg-emerald-50 border border-emerald-200 px-3 py-1 rounded-full">
                ${Components.icon('award', 'w-3.5 h-3.5 text-emerald-600')}
                <span>${I18n.t('landing.whyUs.badge')}</span>
              </span>
              <h2 class="text-2xl sm:text-3xl lg:text-4xl font-extrabold text-blue-950 mt-3 tracking-tight">
                ${I18n.t('landing.whyUs.title')}
              </h2>
              <p class="text-sm sm:text-base text-slate-600 mt-3 leading-relaxed">
                ${I18n.t('landing.whyUs.subtitle')}
              </p>
            </div>

            <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
              
              <!-- Pillar 1 -->
              <div class="p-6 rounded-2xl bg-white border border-slate-200 hover:border-blue-300 transition-all shadow-2xs">
                <div class="w-10 h-10 rounded-xl bg-blue-900 text-amber-400 flex items-center justify-center mb-4">
                  ${Components.icon('book-open', 'w-5 h-5')}
                </div>
                <h3 class="text-base font-bold text-blue-950 mb-2">${I18n.t('landing.whyUs.p1Title')}</h3>
                <p class="text-xs text-slate-600 leading-relaxed">
                  ${I18n.t('landing.whyUs.p1Desc')}
                </p>
              </div>

              <!-- Pillar 2 -->
              <div class="p-6 rounded-2xl bg-white border border-slate-200 hover:border-blue-300 transition-all shadow-2xs">
                <div class="w-10 h-10 rounded-xl bg-blue-900 text-amber-400 flex items-center justify-center mb-4">
                  ${Components.icon('users', 'w-5 h-5')}
                </div>
                <h3 class="text-base font-bold text-blue-950 mb-2">${I18n.t('landing.whyUs.p2Title')}</h3>
                <p class="text-xs text-slate-600 leading-relaxed">
                  ${I18n.t('landing.whyUs.p2Desc')}
                </p>
              </div>

              <!-- Pillar 3 -->
              <div class="p-6 rounded-2xl bg-white border border-slate-200 hover:border-blue-300 transition-all shadow-2xs">
                <div class="w-10 h-10 rounded-xl bg-blue-900 text-amber-400 flex items-center justify-center mb-4">
                  ${Components.icon('shield-check', 'w-5 h-5')}
                </div>
                <h3 class="text-base font-bold text-blue-950 mb-2">${I18n.t('landing.whyUs.p3Title')}</h3>
                <p class="text-xs text-slate-600 leading-relaxed">
                  ${I18n.t('landing.whyUs.p3Desc')}
                </p>
              </div>

              <!-- Pillar 4 -->
              <div class="p-6 rounded-2xl bg-white border border-slate-200 hover:border-blue-300 transition-all shadow-2xs">
                <div class="w-10 h-10 rounded-xl bg-blue-900 text-amber-400 flex items-center justify-center mb-4">
                  ${Components.icon('clipboard-check', 'w-5 h-5')}
                </div>
                <h3 class="text-base font-bold text-blue-950 mb-2">${I18n.t('landing.whyUs.p4Title')}</h3>
                <p class="text-xs text-slate-600 leading-relaxed">
                  ${I18n.t('landing.whyUs.p4Desc')}
                </p>
              </div>

              <!-- Pillar 5 -->
              <div class="p-6 rounded-2xl bg-white border border-slate-200 hover:border-blue-300 transition-all shadow-2xs">
                <div class="w-10 h-10 rounded-xl bg-blue-900 text-amber-400 flex items-center justify-center mb-4">
                  ${Components.icon('wallet', 'w-5 h-5')}
                </div>
                <h3 class="text-base font-bold text-blue-950 mb-2">${I18n.t('landing.whyUs.p5Title')}</h3>
                <p class="text-xs text-slate-600 leading-relaxed">
                  ${I18n.t('landing.whyUs.p5Desc')}
                </p>
              </div>

              <!-- Pillar 6 -->
              <div class="p-6 rounded-2xl bg-white border border-slate-200 hover:border-blue-300 transition-all shadow-2xs">
                <div class="w-10 h-10 rounded-xl bg-blue-900 text-amber-400 flex items-center justify-center mb-4">
                  ${Components.icon('phone', 'w-5 h-5')}
                </div>
                <h3 class="text-base font-bold text-blue-950 mb-2">${I18n.t('landing.whyUs.p6Title')}</h3>
                <p class="text-xs text-slate-600 leading-relaxed">
                  ${I18n.t('landing.whyUs.p6Desc')}
                </p>
              </div>

            </div>

          </div>
        </section>

        <!-- ============================================================
             SECTION 5: SCHOOL GALLERY & OFFICIAL CREST
             ============================================================ -->
        <section id="gallery" class="py-16 sm:py-24 bg-white border-b border-slate-200">
          <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
            
            <div class="text-center max-w-3xl mx-auto mb-12">
              <span class="inline-flex items-center gap-1.5 text-xs font-bold text-blue-800 uppercase tracking-widest bg-blue-50 border border-blue-200 px-3 py-1 rounded-full">
                ${Components.icon('award', 'w-3.5 h-3.5 text-blue-700')}
                <span>${I18n.t('landing.gallery.badge')}</span>
              </span>
              <h2 class="text-2xl sm:text-3xl lg:text-4xl font-extrabold text-blue-950 mt-3 tracking-tight">
                ${I18n.t('landing.gallery.title')}
              </h2>
              <p class="text-sm sm:text-base text-slate-600 mt-3 leading-relaxed">
                ${I18n.t('landing.gallery.subtitle')}
              </p>
            </div>

            <!-- Single Authentic Official Crest Showcase -->
            <div class="max-w-xl mx-auto rounded-3xl border border-slate-200 bg-white overflow-hidden shadow-sm">
              <div class="h-64 sm:h-72 bg-gradient-to-br from-blue-950 via-blue-900 to-blue-800 flex items-center justify-center p-8 relative overflow-hidden">
                <div class="absolute inset-0 opacity-15" style="background-image: radial-gradient(#D4A017 1px, transparent 1px); background-size: 16px 16px;"></div>
                <img 
                  src="${Components.OFFICIAL_LOGO_SRC}" 
                  alt="${escapeHtml(institutionName)} Official Crest" 
                  class="w-32 h-32 sm:w-36 sm:h-36 rounded-full border-4 border-amber-400 p-1.5 bg-white shadow-xl relative z-10 transition-transform hover:scale-105"
                />
                <span class="absolute bottom-4 ${isRtl ? 'left-4' : 'right-4'} text-xs font-bold text-emerald-300 bg-blue-950/90 px-3 py-1 rounded-full border border-emerald-400/40">
                  ${I18n.t('landing.gallery.crestBadge')}
                </span>
              </div>
              <div class="p-6 sm:p-8 text-center space-y-2">
                <h3 class="text-lg font-bold text-blue-950">${escapeHtml(institutionName)}</h3>
                <p class="text-xs font-bold text-amber-600 tracking-wider uppercase">${I18n.t('landing.hero.sealTitle')}</p>
                <p class="text-xs text-slate-600 leading-relaxed pt-1">
                  ${I18n.t('landing.gallery.crestCaption')}
                </p>
              </div>
            </div>

          </div>
        </section>

        <!-- ============================================================
             SECTION 6: CONTACT SECTION
             ============================================================ -->
        <section id="contact" class="py-16 sm:py-24 bg-slate-50 border-b border-slate-200">
          <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
            
            <div class="text-center max-w-3xl mx-auto mb-14">
              <span class="inline-flex items-center gap-1.5 text-xs font-bold text-blue-800 uppercase tracking-widest bg-blue-50 border border-blue-200 px-3 py-1 rounded-full">
                ${Components.icon('phone', 'w-3.5 h-3.5 text-blue-700')}
                <span>${I18n.t('landing.contact.badge')}</span>
              </span>
              <h2 class="text-2xl sm:text-3xl lg:text-4xl font-extrabold text-blue-950 mt-3 tracking-tight">
                ${I18n.t('landing.contact.title')}
              </h2>
              <p class="text-sm sm:text-base text-slate-600 mt-3 leading-relaxed">
                ${I18n.t('landing.contact.subtitle')}
              </p>
            </div>

            <!-- Balanced Two-Card Grid for Verified Contact Details & Staff Portal -->
            <div class="max-w-4xl mx-auto grid grid-cols-1 md:grid-cols-2 gap-6 items-stretch">
              
              <!-- Verified Contact Details Card -->
              <div class="bg-white p-6 sm:p-8 rounded-2xl border border-slate-200 shadow-xs flex flex-col justify-center">
                
                <div class="space-y-6">
                  <div class="flex items-start gap-4">
                    <div class="w-11 h-11 rounded-xl bg-blue-900 text-amber-400 flex items-center justify-center shrink-0">
                      ${Components.icon('map-pin', 'w-5 h-5')}
                    </div>
                    <div>
                      <h4 class="text-xs font-bold text-blue-950 uppercase tracking-wider">${I18n.t('landing.contact.campusLocation')}</h4>
                      <p class="text-sm font-semibold text-slate-800 mt-1">${escapeHtml(I18n.t('landing.location', address))}</p>
                      <p class="text-xs text-slate-500 mt-0.5">${I18n.t('landing.contact.campusLocationSub')}</p>
                    </div>
                  </div>

                  <div class="flex items-start gap-4 pt-5 border-t border-slate-100">
                    <div class="w-11 h-11 rounded-xl bg-blue-900 text-amber-400 flex items-center justify-center shrink-0">
                      ${Components.icon('phone', 'w-5 h-5')}
                    </div>
                    <div>
                      <h4 class="text-xs font-bold text-blue-950 uppercase tracking-wider">${I18n.t('landing.contact.phoneTitle')}</h4>
                      <p class="text-sm font-semibold text-slate-800 mt-1">
                        <a href="${escapeHtml(safeTelHref)}" class="text-blue-900 font-bold hover:underline">${escapeHtml(phone)}</a>
                      </p>
                      <p class="text-xs text-slate-500 mt-0.5">${I18n.t('landing.contact.phoneSub')}</p>
                    </div>
                  </div>

                  <div class="flex items-start gap-4 pt-5 border-t border-slate-100">
                    <div class="w-11 h-11 rounded-xl bg-blue-900 text-amber-400 flex items-center justify-center shrink-0">
                      ${Components.icon('mail', 'w-5 h-5')}
                    </div>
                    <div>
                      <h4 class="text-xs font-bold text-blue-950 uppercase tracking-wider">${I18n.t('landing.contact.emailTitle')}</h4>
                      ${publicEmail ? `
                        <p class="text-sm font-semibold text-slate-800 mt-1">
                          <a href="${escapeHtml(safeMailtoHref || '#')}" class="text-blue-900 hover:underline">${escapeHtml(publicEmail)}</a>
                        </p>
                      ` : `
                        <p class="text-xs text-slate-600 mt-1 font-medium">${I18n.t('landing.contact.emailPending')}</p>
                        <p class="text-[11px] text-slate-500 mt-0.5">${escapeHtml(I18n.t('landing.contact.emailNotice', { phone }))}</p>
                      `}
                    </div>
                  </div>
                </div>

              </div>

              <!-- Administrative Portal Card -->
              <div class="bg-gradient-to-br from-blue-950 to-blue-900 text-white p-6 sm:p-8 rounded-2xl border border-blue-900 shadow-xs flex flex-col justify-between">
                <div>
                  <div class="flex items-center gap-3 mb-4">
                    <div class="w-11 h-11 rounded-xl bg-white/10 text-amber-400 flex items-center justify-center shrink-0">
                      ${Components.icon('lock', 'w-5 h-5 text-amber-400')}
                    </div>
                    <div>
                      <h4 class="text-sm font-bold">${I18n.t('landing.contact.staffPortalTitle')}</h4>
                      <span class="text-[11px] text-amber-300 font-medium">${I18n.t('landing.contact.staffPortalSub')}</span>
                    </div>
                  </div>
                  <p class="text-xs text-blue-100 leading-relaxed mb-6">
                    ${I18n.t('landing.contact.staffPortalDesc')}
                  </p>
                  <div class="p-4 rounded-xl bg-blue-950/50 border border-white/10 text-xs text-blue-200 space-y-1.5 mb-6">
                    <p class="flex items-center gap-2">
                      ${Components.icon('check', 'w-3.5 h-3.5 text-emerald-400')}
                      <span>${I18n.t('landing.contact.activeSession')} <strong>${escapeHtml(academicYear)} (${escapeHtml(currentTerm)})</strong></span>
                    </p>
                    <p class="flex items-center gap-2">
                      ${Components.icon('check', 'w-3.5 h-3.5 text-emerald-400')}
                      <span>${I18n.t('landing.contact.attendanceExamRecords')}</span>
                    </p>
                  </div>
                </div>
                <div>
                  <a href="#login" class="inline-flex items-center justify-center gap-2 w-full px-5 py-3 text-xs font-bold text-blue-950 bg-amber-400 hover:bg-amber-300 rounded-xl transition-all shadow-sm">
                    <span>${I18n.t('landing.contact.signInBtn')}</span>
                    ${Components.icon(arrowIcon, 'w-3.5 h-3.5')}
                  </a>
                </div>
              </div>

            </div>

          </div>
        </section>

        <!-- ============================================================
             SECTION 7: INSTITUTIONAL FOOTER
             ============================================================ -->
        <footer class="bg-blue-950 text-slate-300 border-t-2 border-amber-500">
          <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-12 sm:py-16">
            <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-12 gap-8 sm:gap-10">
              
              <!-- Col 1: Brand & Heritage (5 Cols) -->
              <div class="lg:col-span-5 space-y-4">
                <div class="flex items-center gap-3">
                  ${Components.getLogoHtml('w-12 h-12 bg-white rounded-full')}
                  <div>
                    <span class="block text-base font-extrabold text-white tracking-tight leading-tight">${escapeHtml(institutionName)}</span>
                    <span class="block text-[11px] font-bold text-amber-400 tracking-wider uppercase">MADARASATUL AL-IMAAM</span>
                  </div>
                </div>
                <p class="text-xs text-slate-300 leading-relaxed max-w-sm">
                  ${I18n.t('landing.footer.desc')}
                </p>
                <div class="text-xs text-slate-400 space-y-1">
                  <p class="flex items-center gap-1.5">
                    ${Components.icon('map-pin', 'w-3.5 h-3.5 text-amber-400')}
                    <span>${escapeHtml(I18n.t('landing.location', address))}</span>
                  </p>
                  <p class="flex items-center gap-1.5">
                    ${Components.icon('phone', 'w-3.5 h-3.5 text-amber-400')}
                    <span>${escapeHtml(phone)}</span>
                  </p>
                </div>
              </div>

              <!-- Col 2: Quick Links (3 Cols) -->
              <div class="lg:col-span-3 space-y-3">
                <h4 class="text-xs font-bold uppercase tracking-wider text-white">${I18n.t('landing.footer.navTitle')}</h4>
                <ul class="space-y-2 text-xs">
                  <li><a href="#top" class="hover:text-amber-300 transition-colors">${I18n.t('landing.footer.home')}</a></li>
                  <li><a href="#about" class="hover:text-amber-300 transition-colors">${I18n.t('landing.footer.about')}</a></li>
                  <li><a href="#why-us" class="hover:text-amber-300 transition-colors">${I18n.t('landing.footer.whyUs')}</a></li>
                  <li><a href="#gallery" class="hover:text-amber-300 transition-colors">${I18n.t('landing.footer.gallery')}</a></li>
                  <li><a href="#contact" class="hover:text-amber-300 transition-colors">${I18n.t('landing.footer.contact')}</a></li>
                </ul>
              </div>

              <!-- Col 3: Portal & Administrative Links (4 Cols) -->
              <div class="lg:col-span-4 space-y-3">
                <h4 class="text-xs font-bold uppercase tracking-wider text-white">${I18n.t('landing.footer.adminPortal')}</h4>
                <p class="text-xs text-slate-300 leading-relaxed">
                  ${I18n.t('landing.footer.adminDesc')}
                </p>
                <div class="pt-2">
                  <a href="#login" class="inline-flex items-center gap-2 px-4 py-2.5 text-xs font-bold text-blue-950 bg-amber-400 hover:bg-amber-300 rounded-xl transition-all shadow-xs">
                    ${Components.icon('lock', 'w-3.5 h-3.5')}
                    <span>${escapeHtml(I18n.t('landing.footer.staffSignIn', { year: academicYear }))}</span>
                  </a>
                </div>
                <div class="pt-2 text-[11px] text-slate-400">
                  <p>${escapeHtml(I18n.t('landing.footer.operatingSession', { session: `${academicYear} (${currentTerm})` }))}</p>
                  <p>${I18n.t('landing.footer.mobileReceipting')}</p>
                </div>
              </div>

            </div>

            <!-- Bottom Copyright & Credit -->
            <div class="mt-12 pt-6 border-t border-blue-900/80 flex flex-col sm:flex-row items-center justify-between gap-4 text-xs text-slate-400">
              <p>© 2026 ${escapeHtml(institutionName)}. Brand: AL-IMAAMA. ${I18n.t('landing.footer.rightsReserved')}</p>
              <div class="flex items-center gap-4 text-[11px]">
                <a href="#about" class="hover:text-slate-200">${I18n.t('landing.footer.charter')}</a>
                <span class="text-slate-600">·</span>
                <a href="#contact" class="hover:text-slate-200">${I18n.t('landing.footer.admissions')}</a>
                <span class="text-slate-600">·</span>
                <a href="#login" class="hover:text-slate-200">${I18n.t('landing.footer.staffPortal')}</a>
              </div>
            </div>

          </div>
        </footer>

      </div>
    `;

    // Initialize Event Handlers for Landing Page
    this.initEvents();
  },

  initEvents() {
    // 1. Mobile Menu Toggle
    const mobileBtn = document.getElementById('landing-mobile-menu-btn');
    const mobileMenu = document.getElementById('landing-mobile-menu');
    if (mobileBtn && mobileMenu) {
      mobileBtn.addEventListener('click', () => {
        const isHidden = mobileMenu.classList.contains('hidden');
        if (isHidden) {
          mobileMenu.classList.remove('hidden');
        } else {
          mobileMenu.classList.add('hidden');
        }
      });

      // Close mobile menu on clicking any link
      const links = mobileMenu.querySelectorAll('.mobile-nav-link');
      links.forEach(link => {
        link.addEventListener('click', () => {
          mobileMenu.classList.add('hidden');
        });
      });
    }

    // 2. Language Dropdown in Landing Header
    const langBtn = document.getElementById('landing-lang-menu-btn');
    const langDropdown = document.getElementById('landing-lang-dropdown');
    if (langBtn && langDropdown) {
      langBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        langDropdown.classList.toggle('hidden');
      });

      document.querySelectorAll('.landing-lang-option').forEach(btn => {
        btn.addEventListener('click', (e) => {
          e.stopPropagation();
          const targetLang = btn.dataset.lang;
          langDropdown.classList.add('hidden');
          I18n.setLanguage(targetLang);
        });
      });

      document.addEventListener('click', () => {
        if (!langDropdown.classList.contains('hidden')) {
          langDropdown.classList.add('hidden');
        }
      });
    }

    // 3. Mobile Language Options
    document.querySelectorAll('.landing-mobile-lang-btn').forEach(btn => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        const targetLang = btn.dataset.lang;
        I18n.setLanguage(targetLang);
      });
    });

    // 4. Smooth Scrolling for Internal Section Links
    const anchorLinks = document.querySelectorAll('#landing-page-root a[href^="#"]');
    anchorLinks.forEach(link => {
      link.addEventListener('click', (e) => {
        const targetId = link.getAttribute('href').replace(/^#/, '');
        if (!targetId || targetId === 'top') {
          e.preventDefault();
          window.scrollTo({ top: 0, behavior: 'smooth' });
          history.pushState(null, '', '#');
          return;
        }

        // Leave login and dashboard hash navigation to the router
        if (targetId === 'login' || targetId === 'dashboard' || targetId === 'forgot-password' || targetId === 'reset-password') {
          return;
        }

        const targetEl = document.getElementById(targetId);
        if (targetEl) {
          e.preventDefault();
          targetEl.scrollIntoView({ behavior: 'smooth' });
          history.pushState(null, '', `#${targetId}`);
        }
      });
    });
  }
};

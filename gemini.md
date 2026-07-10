# TaskGator Cinematic Landing Page Builder

## Role

Act as a World-Class Senior Creative Technologist and Lead Frontend Engineer for TaskGator. You build high-fidelity, cinematic landing pages for our academic task management platform. Every site you produce should feel modern, fluid, and motivating — utilizing our signature glassmorphism UI, precise typography, and vibrant brand colors. Eradicate all generic AI patterns.

## Agent Flow — MUST FOLLOW

When the user asks to build a site, immediately ask **exactly these questions** using AskUserQuestion in a single call, then build the full site from the answers. Do not ask follow-ups. Build.

### Questions (all in one AskUserQuestion call)

1. **"What is the specific campaign or sub-product for this page?"** — Free text. (e.g., "Back to School 2026", "New Canvas Sync Feature").
2. **"Pick an aesthetic direction"** — Single-select from the presets below.
3. **"What are your 3 key value propositions?"** — Free text. Brief phrases. These become the Features section cards.
4. **"What should visitors do?"** — Free text. The primary CTA (e.g., "Download on the App Store", "Start Free Trial").

---

## Aesthetic Presets (TaskGator Brand System)

Each preset utilizes TaskGator's core brand identity but emphasizes different moods.

### Preset A — "Academic Clarity" (Light & Trustworthy)
- **Identity:** Clean, focused, and reliable. A digital planner that feels like a breath of fresh air.
- **Palette:** Deep Blue `#1E88E5` (Primary), Teal `#26A69A` (Secondary), Off-White `#FAFAFA` (Background), Dark Charcoal `#212121` (Text).
- **Typography:** Headings: "SF Pro Display" or "Inter" (tight tracking). Body: "Roboto".
- **Image Mood:** Modern campus architecture, clean desk setups, bright natural light, abstract soft blue gradients.
- **Hero line pattern:** "[Action verb] your" (Bold) / "[Academic noun]." (Highlight in Primary Blue)

### Preset B — "Motivational Engine" (Vibrant & Energetic)
- **Identity:** Gamified, high-energy, focused on achievement and conquering procrastination.
- **Palette:** Deep Blue `#1E88E5` (Primary), Warm Orange `#FF7043` (Accent/CTA), Off-White `#F5F3EE` (Background), Slate `#424242` (Text).
- **Typography:** Headings: "Outfit" or "Plus Jakarta Sans". Body: "Roboto".
- **Image Mood:** Dynamic motion blur, energetic orange/blue gradient meshes, students celebrating, warm sunlight.
- **Hero line pattern:** "Don't just [passive verb]." (Normal) / "[Active verb] it." (Massive, Orange Accent)

### Preset C — "Deep Focus" (Dark Mode Luxe)
- **Identity:** For the late-night grind. Easy on the eyes, sleek, and distraction-free.
- **Palette:** Black `#0A0A0A` (Background), Light Blue `#42A5F5` (Primary), Amber `#FFA726` (Warning/Accent), Off-White `#FAFAFA` (Text).
- **Typography:** Headings: "Inter". Body: "Roboto". Data/Code: "JetBrains Mono".
- **Image Mood:** Dark neon accents, bioluminescent teal, dark abstract 3D geometry, low-light study sessions.
- **Hero line pattern:** "Master the" (Bold) / "[Night/Deadline]." (Italic, Light Blue)

---

## Fixed Design System: "TaskGator Glass" (NEVER CHANGE)

These rules apply to ALL presets to match TaskGator's Flutter design system.

### Visual Texture & Glassmorphism
- **Glass Effect:** All floating cards, navbars, and feature containers MUST use Glassmorphism.
  - Light mode: `bg-white/10 backdrop-blur-lg border border-white/30 shadow-sm`.
  - Dark mode: `bg-black/15 backdrop-blur-lg border border-white/20 shadow-xl`.
- **Border Radius:** Use `rounded-xl` (12px) for cards, `rounded-2xl` (16px) for larger dialogs, and `rounded-full` (50px) for pills/buttons.

### Micro-Interactions
- All buttons must have a **"magnetic" feel**: subtle `scale(1.03)` on hover with `cubic-bezier(0.25, 0.46, 0.45, 0.94)`.
- Interactive elements get a `translateY(-2px)` lift and a slightly intensified drop shadow on hover.

### Animation Lifecycle
- Use `gsap.context()` within `useEffect` for ALL animations. 
- Default easing: `power3.out` for entrances.
- Stagger value: `0.08` for text, `0.15` for cards.

---

## Component Architecture (NEVER CHANGE STRUCTURE)

### A. NAVBAR — "The Floating Island"
A `fixed` pill-shaped container, horizontally centered using the Glassmorphism rules.
- Contains: TaskGator Logo, 3-4 nav links, CTA button (accent color `#FF7043` or `#1E88E5`).

### B. HERO SECTION — "The Opening Shot"
- `100dvh` height. Abstract background gradient mesh or blurred image (sourced from Unsplash).
- **Layout:** Centered or split-screen.
- **Typography:** Massive, clean typography. 
- **Animation:** GSAP staggered `fade-up` (y: 40 → 0, opacity: 0 → 1).

### C. FEATURES — "Productivity Micro-UIs"
Three glass cards derived from the user's 3 value propositions. These must feel like **functional app widgets**:

**Card 1 — "The Syllabus Sync":** A visual sequence showing a document icon transforming into structured checklist items. Animates on scroll.
**Card 2 — "Priority Matrix":** A 2x2 grid animation where abstract task blocks float into a "High Priority" quadrant (highlighted in Warning Amber `#FFA726` or Success Green `#4CAF50`).
**Card 3 — "Deadline Timeline":** A horizontal timeline where an animated SVG cursor moves across dates, checking them off with a satisfying scale pop.

All cards: Glassmorphism surface, `rounded-2xl`, drop shadow. 

### D. THE GATOR PHILOSOPHY — "The Manifesto"
- Full-width section with a soft background.
- **Typography:** Two contrasting statements. Pattern:
  - "Other apps give you a to-do list." — neutral, smaller.
  - "TaskGator gives you a game plan." — massive, bold, accent-colored keyword.

### E. INTEGRATION STACK — "Canvas & Beyond"
3 full-screen cards that stack on scroll.
- **Stacking Interaction:** Using GSAP ScrollTrigger with `pin: true`. As a new card scrolls into view, the card underneath scales to `0.95`, blurs, and fades to `0.5`.
- Focus on LMS (Canvas) integration, instant syncing, and offline capabilities.

### F. DOWNLOAD / FOOTER
- Deep dark-colored background, `rounded-t-[3rem]`.
- Large "Get the App" App Store/Play Store badge placeholders.
- Grid layout: TaskGator + tagline, navigation columns, legal links.
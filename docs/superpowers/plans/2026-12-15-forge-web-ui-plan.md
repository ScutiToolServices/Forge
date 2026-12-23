# Forge Web UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build Forge web UI (static page `/`) for sandbox management and SSH keys.

**Architecture:** Static HTML/JS page serving as admin console. Authentication via password stored in session storage. All API calls relative to service base.

**Tech Stack:** Native HTML/CSS/JS (no framework, reuse `ToolCommon` styles).

**Spec:** Task 3B requirements.

## Global Constraints

- Relative URLs only.
- Full page width.
- No CDN/external assets.
- No reduced-motion handling.
- Dialogs: Autofocus primary button; destructive focuses Cancel.
- Sign-in: password only in memory.
- `needs_setup` -> `admin/`.

---

### Task 1: Initialize Web Assets

**Files:**
- Create: `web/index.html`
- Copy: `web/icon.png` (from `ToolCommon`)
- Copy: `web/service-icon.png` (from `ToolCommon`)

- [ ] **Step 1: Create web directory**
- [ ] **Step 2: Copy icon assets**
- [ ] **Step 3: Scaffold `web/index.html`** (basic shell structure from `ToolCommon`)

### Task 2: Implement Authentication Flow

**Files:**
- Modify: `web/index.html`

- [ ] **Step 1: Implement `needs_setup` check** (`GET admin/state`)
- [ ] **Step 2: Add password sign-in form**
- [ ] **Step 3: Handle session auth (password in memory only)**

### Task 3: Implement Sandbox Management

**Files:**
- Modify: `web/index.html`

- [ ] **Step 1: Implement Sandbox List** (`GET forge/admin/sandboxes`)
- [ ] **Step 2: Implement Create, Start, Stop, Delete actions**
- [ ] **Step 3: Implement Edit Grants & Open Port actions**
- [ ] **Step 4: Implement ZIP Upload & Download**

### Task 4: Implement SSH Key Management

**Files:**
- Modify: `web/index.html`

- [ ] **Step 1: Implement SSH Keys List**
- [ ] **Step 2: Implement Add & Delete SSH Keys**
- [ ] **Step 3: Implement SSH Command display**

### Task 5: UI Refinement & Verification

- [ ] **Step 1: Apply layout/width rulings**
- [ ] **Step 2: Verify accessibility (focus, contrast, semantic elements)**
- [ ] **Step 3: Manual check (mobile responsiveness, navigation)**

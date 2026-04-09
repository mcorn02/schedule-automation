# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Purpose

This project automates the creation of **Daily Assignment Sheets** from a weekly **Front of House (FoH) Schedule**. A manager currently maintains a weekly schedule spreadsheet and must manually produce a daily assignment sheet for each day. The automation reads the weekly schedule and generates a filled-out daily assignment sheet.

## Domain Model

### Weekly FoH Schedule (input)
- A week-at-a-glance grid: rows = employees, columns = days (Mon–Sun)
- Each cell contains: shift time range (e.g. `6am-2pm`) and role keywords
- Role keywords found in schedule: `Opening`, `Closing`, `Cashier`, `Barista`, `Expo`, `Runner`, `Take Out` (TO), `Host`, `Mid`
- Special values: `OFF` (not working), `R/O` (requested off / on-call)
- A headcount row (integer) appears at the bottom of each day column

### Daily Assignment Sheet (output)
Produced per-day from the weekly schedule. Fields to populate:

**Header:**
- Date, Day of week
- AM Manager, PM Manager, Mid (manager names for each shift period)

**Staff tables** (two grids — one for AM-heavy staff, one for closers):
- Name, Shift (time range), First 10 (break), Lunch, Last 10 (break)

**Register assignments:**
- AM Left Reg, AM Right Reg, PM Left Reg, PM Right Reg

**Role assignments (right-side box):**
- Barista main, Barista backup
- Expo, Runner
- Dry Stock 9AM, Dry Stock 3PM
- Phone & Pick Up Orders (Take out), Take Out Backup
- Pastry/Cookie Cases & Display
- Baguette Basket & Bread Wall Fronter
- Water & Coffee Station
- Biscotti/Crouton/Granola Display & Beverage Cooler
- Trash Dump AM/PM

### Role-to-assignment mapping
Employees on the schedule are tagged with roles that map directly to the assignment sheet fields:
- `Barista` → Barista main or backup
- `Expo` → Expo
- `Runner` → Runner
- `Take Out` / `TO` → Take Out or Take Out Backup
- `Cashier` → Register assignments (AM or PM depending on shift start time)
- `Opening` / `Closing` / `Mid` → used to slot into AM vs PM sections

## Source Data Files

- `3.23.2026 FoH Schedule.pdf` — example weekly schedule (week of March 23, 2026)
- `Daily_Assignment_Template.pdf` — blank daily assignment sheet template to fill out

## Key Implementation Decisions (to be made)

- **Input format**: The weekly schedule may come as a PDF, Excel/Google Sheets export, or direct Sheets API access. PDF parsing will require a library like `pdfplumber` (Python) or similar.
- **Output format**: The daily sheet could be generated as a PDF (filled form or rendered HTML→PDF), a Google Doc, or printed directly.
- **Assignment logic**: Some fields (Barista main vs backup, register assignments) require heuristics or manager-configurable rules since the weekly schedule doesn't always fully specify them.

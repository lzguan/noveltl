# Documentation

**Last updated:** 2026-12-17

This folder contains human-facing documentation for NovelTL, organized by audience. Since this project is actively developed, docs focus on concepts and workflows rather than every implementation detail - refer directly to the source code for exact behavior.

## User Guide

How to use the Editor and Reader applications:

- [user-guide/README.md](user-guide/README.md): User guide index
  - [user-guide/editor/](user-guide/editor/README.md): Editor usage guide
  - [user-guide/reader/](user-guide/reader/README.md): Reader usage guide

## Deployment

Production self-hosting guides are next to their Compose stacks in [`deploy/`](../deploy/README.md):

- [deploy/README.md](../deploy/README.md): Deployment overview
- [deploy/editor/README.md](../deploy/editor/README.md): Editor VPS deployment guide
- [deploy/reader/README.md](../deploy/reader/README.md): Reader VPS deployment guide

## Developer Guide

Setting up a development environment and running project workflows:

- [dev/onboarding.md](dev/onboarding.md): Devcontainer and local Docker setup
- [dev/scripts.md](dev/scripts.md): Migrations, OpenAPI generation, checks, and tests

## Architecture

High-level conceptual docs for core subsystems:

- [architecture/editor/](architecture/editor/README.md): Editor synchronization, controller, managers, and rendering
- [architecture/labels.md](architecture/labels.md): Label groups, versioned label data, and text annotations
- [architecture/memory/](architecture/memory/README.md): Memory preprocessing and batch-translation motivation

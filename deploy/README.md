# Production Deployment

NovelTL consists of two independently deployable services, one for the editor and the other for the reader. The reader may generate API keys for editors to connect to and upload novels.

```mermaid
flowchart LR
    Translator(["Translator Browser"]) -->|HTTPS| EditorCaddy

    subgraph Editor["Editor VPS (deploy/editor)"]
        EditorCaddy["Caddy + Editor SPA"] --> EditorAPI["Editor Backend + Workers"]
        EditorAPI --> EditorDB[("Postgres")]
        EditorAPI --> EditorRedis[("Redis")]
    end

    EditorAPI -.->|"Object Storage"| S3[("S3 / R2 (or Garage)")]
    EditorAPI -.->|"LLM / NER APIs"| External["External AI Services"]
    EditorAPI -->|"Publish via Reader API Key"| ReaderCaddy

    Visitor(["Reader Browser"]) -->|HTTPS| ReaderCaddy

    subgraph Reader["Reader VPS (deploy/reader)"]
        ReaderCaddy["Caddy"] --> ReaderUI["Reader Frontend (SSR)"]
        ReaderCaddy --> ReaderAPI["Reader Backend"]
        ReaderUI --> ReaderAPI
        ReaderAPI --> ReaderDB[("Postgres")]
    end
```

For instructions on how to deploy, see
- [vps-setup.md](./vps-setup.md) — VPS setup for dummies (SSH, firewall, Docker, CI auto-deploy)
- [editor/README.md](./editor/README.md) for editor deployment
- [reader/README.md](./reader/README.md) for reader deployment
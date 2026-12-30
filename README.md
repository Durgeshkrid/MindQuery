# QueryMind ERP Analytics

QueryMind is a FastAPI and Next.js application for tenant-specific ERP analytics. Each tenant has its own connections, selected database objects, column metadata, workspace roles and saved queries.

## Run locally

Use Python 3.13 and Node.js 20.9 or newer. From the project directory, run the following in PowerShell.

```powershell
python -m venv .venv
& ./.venv/Scripts/python.exe -m pip install -r backend/requirements.txt
& ./.venv/Scripts/python.exe -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port 8000
```

In a second terminal run the frontend.

```powershell
cd frontend
npm ci
npm run dev
```

Open http://localhost:3000 for the chat interface. Open http://localhost:3000/workspace for tenant management and ERP configuration. API documentation is available at http://127.0.0.1:8000/docs. On macOS or Linux use `.venv/bin/python` for Python commands. For a production frontend build use `npm run build` and `npm run start`. Set `API_URL` before building if the backend is hosted elsewhere.

## Information Dynamics product assistant

Open http://localhost:3000 or http://localhost:3000/assistant. Use the assistant sidebar to switch between product knowledge and web research. Conversation history is kept in the current browser session view and resets on reload. The catalog is discovered from the official [Information Dynamics website](https://infodynamic.net/). Select a product or include its name in a question. The backend reads the corresponding official product page and caches its contents for ten minutes. Answers include an overview and relevant details, with the source available under **Sources**. Catalog discovery refreshes after 24 hours or when you select **Refresh**. If a page refresh fails, previously saved content is marked as stale.

Select **Public web research** to search public sources. QueryMind tries Groq Browser Search when `GROQ_API_KEY` is configured, then Brave Search when `BRAVE_SEARCH_API_KEY` is configured, then Bing RSS and DuckDuckGo HTML. The last two require no key and may be unavailable or return no relevant results. Groq errors or answers without source URLs trigger fallback. The chat shows the provider that returned the answer.

Set `GROQ_SEARCH_MODEL` to a supported Browser Search model if needed. The default is `openai/gpt-oss-20b`. Set `PUBLIC_WEB_RESEARCH_ENABLED=false` to disable public research. Set environment variables in the backend terminal before starting FastAPI. Groq Browser Search availability depends on the model and Groq endpoint. It cannot be used with structured outputs. Searches run only when the user selects public web research.

```powershell
$env:GROQ_API_KEY="your_groq_key"
$env:GROQ_SEARCH_MODEL="openai/gpt-oss-20b"
$env:BRAVE_SEARCH_API_KEY="your_brave_key"
```

See [Groq Browser Search](https://console.groq.com/docs/tool-use/built-in-tools/browser-search) for supported models.

When search falls back, expand **Search attempts** under the answer to see each provider's status. If all providers fail, the chat error includes the same statuses. A credentials or model error can be resolved by checking the backend environment and restarting FastAPI. Public search services can also rate limit or return no relevant results.

The local provider assembles relevant passages from the retrieved content. A configured OpenAI, Anthropic or Ollama provider can paraphrase public passages. Public search may return no relevant results when providers are unavailable or block requests. The assistant reports this condition instead of displaying unrelated results. Website structure changes may require updating the catalog extractor.

### Browser extension

Start the backend and frontend, then follow `browser-extension/README.md` to load the extension in Chrome or Edge. The toolbar popup opens the hosted assistant. Change its service URL in extension Settings if the web app is hosted elsewhere.

Build the extension archive with `python browser-extension/build.py`. Firefox compatibility and store publication have not been verified.

The extension opens the existing ERP workspace. Tenant users authenticate through the Workspace link using a one-time code delivered to their registered email or mobile. Workspace chat and dynamic-query APIs require a valid session and the role selected during sign-in. See **Workspace OTP authentication** below for provider configuration and deployment notes.

### Tenant creation troubleshooting

Open http://127.0.0.1:8000/v2/status. The updated backend returns `{"api_version":2,"tenant_management":true}`. A 404 means the frontend is connected to an older backend or the wrong port.

Stop the old FastAPI process with Ctrl+C and restart it from the updated QueryMind directory using the command above. Restart the frontend as well. If you use a different backend port, set `API_URL` to that backend URL before starting the frontend or rebuilding it. Preserve your existing `querymind-state.db` when updating the code.

## Tenant workflow

1. Open **Tenant workspace**, then **Tenant management** and create a tenant. A connection is optional at creation.
2. Open **Database connections**. Add an Oracle, PostgreSQL, MySQL or SQLite connection. Test connection checks connectivity without requiring table selections. Save the connection and select **Activate**.
3. Open **Database object explorer**. The active connection is discovered automatically. Choose a schema if needed, refresh discovery, and select tables or views. Expand an object to inspect its columns and available relationships.
4. Open **Column metadata**. Choose a selected object, include the required columns, and enter business aliases and notes. Save the metadata.
5. Open **Workspace roles**. Create a role and select the objects and columns it can use in its report definitions.
6. Open **Query library**. Create a query for a role and connection. Select a starting object, add joins where needed, choose output columns and aggregations, and optionally add filters and sorting. Save and test the query.
7. Open **User directory**. Add users with registered email/mobile and assign one or more workspace roles. Open **Workspace entry**, sign in with the tenant and registered contact, verify the OTP, and select an assigned role. Then use **Query chat** for authorized questions. New questions can generate a report without a saved query. Results show the active connection, SQL and elapsed time. Query logs are available per tenant.

Switch tenants using the header selector. New tenants have no active database and do not use the demo database automatically. Reports run against the selected tenant's active connection. A query associated with another connection returns an error.

## Connection details

For Oracle enter the host, port, service name and credentials. The application uses python-oracledb Thin mode. For PostgreSQL and MySQL enter the database name. SQLite requires an existing database file path on the backend machine. The Python requirements include the corresponding drivers.

Database schema discovery uses SQLAlchemy reflection. Oracle, PostgreSQL and MySQL require testing against your own servers. The included automated integration tests use SQLite.

The explorer loads table and view names first. Column and relationship metadata loads when you expand an individual object or select it. This avoids reflecting every object in a large schema at once.

Connection credentials entered in the form are stored in the local application state database. Protect this database and its backups. The tenant administration APIs are still intended for a trusted administrative environment and must be placed behind an administrator authentication layer or private network before public production exposure. Workspace query execution requires OTP-authenticated sessions and a tenant-assigned role.

## Report definitions

The query builder supports inner joins, output columns, SUM, COUNT, AVG, MIN, MAX, grouping, HAVING, comparison filters, date periods, day/month/year buckets, sorting, row limits and derived CTEs or subqueries. Join objects in order from the starting object. Select the relevant columns in the role before defining a query.

For a date filter choose the period operator and a supported period such as last quarter, last month, this month, last year or this year. A period in the chat question can override the configured period. Reports without a date filter reject such a request.

Chat runs an exact saved question when available. Otherwise it generates a new analytics plan from the active connection's selected schema and role. The plan is compiled into SQLAlchemy SQL for the active dialect. It can use selected column aliases, notes, relationships, conversation context and optional saved examples. It does not train on business records.

The default **local** planner works without an external model for simple questions about totals, counts, averages, grouping and relative dates. It uses declared single-column relationships and asks for clarification when it cannot resolve a measure. It has limited language understanding. For broader natural-language planning, configure OpenAI, Anthropic or Ollama under **Model settings** and choose a compatible model. Configure `OPENAI_API_KEY` or `ANTHROPIC_API_KEY` in the backend environment for those providers. For Ollama, enter the server URL and model name. A token budget of 2,048 or more is useful for complex plans.

External providers receive the question, selected schema metadata, relevant saved examples and previous plan when available. They do not receive result rows from this planning step. Dynamic settings control generation retries, example count, summaries and query timeout. **Query limits** sets the global row cap.

The dynamic API is `POST /v2/tenants/{tenant}/dynamic-query` with `role_id`, `question` and optional `previous_plan`. The chat endpoint also invokes it for new questions when enabled. The application generates structured plans rather than executing arbitrary model-written SQL. Legacy reports remain available for migrated workspaces.

Example questions include

- Total invoice amount by region
- Show monthly sales for last year
- Which customers have the highest revenue?
- Only for last quarter
- Group it by region

These require matching business metadata and, for joins, known relationships. The local planner may ask for clarification or need a saved report for complex questions. Remote models may also need clarification. Generated reports should be reviewed for business correctness.

Query timeout handling uses SQLite's progress callback, PostgreSQL statement timeout, MySQL's `MAX_EXECUTION_TIME` and Oracle's per-call timeout. Oracle's limit applies to individual database calls. Driver and server support varies. Metadata discovery and model requests have separate timings.

## State and migration

Application configuration is stored in `querymind-state.db` at the project root. Set `QUERYMIND_STATE` to use another path. Back up this database before upgrading.

On first startup, migration 2 creates tenant storage and migration 3 copies the previous single-workspace configuration into a **Default tenant**. Existing connections, mapped objects, role workspaces, examples and recent logs are preserved. The previous active profile becomes the default tenant's active connection. Migration markers prevent repeated imports on restart.

When upgrading an existing installation, retain its application state database and any database files it references. Copy the new application code over the old code and restart the backend. The included `commerce.db` is a sample database. The migration does not overwrite the ERP database.

## API overview

The tenant API is under `/v2`. Replace `{tenant}`, `{connection}`, `{object}`, `{role}` and `{query}` with IDs.

| Method and path | Purpose |
| --- | --- |
| GET, POST `/v2/tenants` | List or create tenants |
| PUT `/v2/tenants/{tenant}` | Update a tenant |
| GET, POST `/v2/tenants/{tenant}/connections` | List or create connections |
| PUT `/v2/tenants/{tenant}/connections/{connection}` | Update a connection |
| POST `/v2/tenants/{tenant}/connections/test` | Test connection only |
| PUT `/v2/tenants/{tenant}/active-connection` | Select the active connection |
| GET `/v2/tenants/{tenant}/connections/{connection}/discover` | Discover schemas, tables and views |
| GET, PUT `/v2/tenants/{tenant}/objects` | List or select objects |
| PUT `/v2/tenants/{tenant}/objects/{object}/columns` | Save column metadata |
| POST `/v2/tenants/{tenant}/objects/{object}/refresh` | Refresh columns |
| DELETE `/v2/tenants/{tenant}/objects/{object}` | Remove an object selection |
| GET, POST `/v2/tenants/{tenant}/roles` | List or create roles |
| PUT `/v2/tenants/{tenant}/roles/{role}` | Update a role |
| GET, POST `/v2/tenants/{tenant}/queries` | List or create role queries |
| PUT, DELETE `/v2/tenants/{tenant}/queries/{query}` | Update or delete a query |
| POST `/v2/tenants/{tenant}/queries/{query}/test` | Run a saved query |
| POST `/v2/tenants/{tenant}/chat` | Ask a question or run a selected query |
| GET `/v2/tenants/{tenant}/logs` | List tenant query logs |

The earlier single-workspace API remains available for compatibility. New integrations should use the tenant API.

## Tests

```powershell
& ./.venv/Scripts/python.exe -m pytest backend/test_app.py backend/test_tenants.py backend/test_dynamic.py backend/test_product_assistant.py backend/test_public_research.py -q
cd frontend
npm run build
```

The tenant integration test covers tenant creation without a database, connectivity, table and view discovery, metadata, roles, report creation, chat, persistence and tenant-specific records. Dynamic tests cover new questions, joins, follow-ups, generated CTEs and date SQL compilation for the four dialects. Provider responses are mocked in tests. Live provider and non-SQLite database testing remain necessary. The legacy evaluation remains available through `backend/evaluate.py`.

## Workspace OTP authentication

QueryMind includes tenant-scoped, passwordless workspace sign-in. Users are managed in **Workspace → User directory** and must have an active account, a registered email/mobile and at least one role assigned under that tenant. Email OTP delivery uses SendGrid; SMS delivery is provider-independent and posts a JSON payload to a configured HTTPS endpoint.

Configure these environment variables for the FastAPI process (never commit real values):

```dotenv
QUERYMIND_AUTH_SECRET=replace-with-a-long-random-secret
SENDGRID_API_KEY=your-sendgrid-api-key
SENDGRID_FROM_EMAIL=verified-sender@example.com
QUERYMIND_SMS_ENDPOINT=https://your-sms-provider.example/api/messages
QUERYMIND_SMS_API_TOKEN=your-provider-token
QUERYMIND_SMS_TEMPLATE=optional-template-id
QUERYMIND_OTP_TTL_SECONDS=300
QUERYMIND_OTP_MAX_ATTEMPTS=5
QUERYMIND_SESSION_TTL_SECONDS=28800
```

Generate a secret locally, for example with `python -c "import secrets; print(secrets.token_urlsafe(48))"`. `QUERYMIND_AUTH_SECRET` is required for stable production OTP hashing; if omitted, QueryMind creates a process-local development secret and existing OTP challenges will not survive a restart. SendGrid requires a verified sender identity. The SMS adapter expects `POST` JSON with `to`, `message` and `template`, plus an optional Bearer token; adapt the payload in `backend/auth_service.py` if your provider uses a different contract.

Authentication endpoints:

- `POST /v2/auth/request-otp`
- `POST /v2/auth/verify-otp`
- `POST /v2/auth/select-role` (Bearer session token)
- `GET /v2/auth/me` (Bearer session token)
- `POST /v2/auth/logout` (Bearer session token)

Tenant user directory endpoints:

- `GET /v2/tenants/{tenant_id}/users`
- `POST /v2/tenants/{tenant_id}/users`
- `PUT /v2/tenants/{tenant_id}/users/{user_id}`
- `DELETE /v2/tenants/{tenant_id}/users/{user_id}`

OTP challenges and session tokens are stored as hashes. The browser keeps the issued bearer token in session storage after the user selects a role. Configure HTTPS and restrict access to the tenant administration APIs before exposing this deployment to the public internet.

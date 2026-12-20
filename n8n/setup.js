// Builds the n8n credentials from environment variables, so no secret is ever
// stored in the repository (n8n encrypts them with N8N_ENCRYPTION_KEY on import),
// and fills the workflow's Config node from the environment.
// Usage: node setup.js <credentials-out.json> <workflow-out.json>
const fs = require("node:fs");

function required(name) {
  const value = process.env[name];
  if (!value) {
    console.error(`Missing environment variable ${name}`);
    process.exit(1);
  }
  return value;
}

const credentials = [
  {
    id: "leadsPostgres001",
    name: "Leads database",
    type: "postgres",
    data: {
      host: "db",
      port: 5432,
      database: required("LEADS_DB_NAME"),
      user: required("LEADS_DB_USER"),
      password: required("LEADS_DB_PASSWORD"),
      ssl: "disable",
    },
  },
  {
    id: "mailpitSmtp00001",
    name: "Mailpit SMTP",
    type: "smtp",
    data: { host: required("SMTP_HOST"), port: Number(required("SMTP_PORT")), secure: false, disableStartTls: true },
  },
  {
    id: "scoringApiKey001",
    name: "Scoring API key",
    type: "httpHeaderAuth",
    data: { name: "X-API-Key", value: required("SCORING_API_KEY") },
  },
  {
    id: "leadWebhookAuth1",
    name: "Lead webhook secret",
    type: "httpHeaderAuth",
    data: { name: "X-Webhook-Secret", value: required("N8N_WEBHOOK_SECRET") },
  },
];

const [credentialsOut, workflowOut] = process.argv.slice(2);
fs.writeFileSync(credentialsOut, JSON.stringify(credentials), { mode: 0o600 });

const workflow = JSON.parse(fs.readFileSync("/workflows/lead-automation.json", "utf8"));
const config = workflow.nodes.find((node) => node.name === "Config");
const values = {
  operatorEmail: required("OPERATOR_EMAIL"),
  mailFrom: required("MAIL_FROM"),
  approvalPageUrl: required("APPROVAL_PAGE_URL"),
};
for (const assignment of config.parameters.assignments.assignments) {
  if (assignment.name in values) assignment.value = values[assignment.name];
}
fs.writeFileSync(workflowOut, JSON.stringify(workflow));

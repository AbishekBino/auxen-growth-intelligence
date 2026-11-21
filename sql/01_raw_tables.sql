-- Raw tables: data exactly as loaded, plus a fingerprint (row_hash) used to detect changes.
CREATE TABLE IF NOT EXISTS raw.auxen_leads (
  lead_id text PRIMARY KEY,
  client_id text,
  created_date date NOT NULL,
  source text NOT NULL CHECK (source IN ('instagram_organic','instagram_dm','whatsapp','referral','linkedin','marketplace_freelance','website_form','college_network','cold_outreach','other')),
  source_detail text, utm_campaign text,
  lead_type text NOT NULL CHECK (lead_type IN ('inbound','outbound')),
  service_interest text NOT NULL CHECK (service_interest IN ('web_dev','app_dev','ui_ux','graphic_design','ai_automation','data_dashboard','other')),
  client_type text, region text,
  first_response_date date,
  qualified_flag boolean NOT NULL DEFAULT false,
  qualified_date date, proposal_sent_date date,
  quote_value_inr numeric(12,2) CHECK (quote_value_inr IS NULL OR quote_value_inr >= 0),
  outcome text NOT NULL CHECK (outcome IN ('open','won','lost')),
  outcome_date date, lost_reason text,
  acquisition_effort_hours numeric(8,2) CHECK (acquisition_effort_hours IS NULL OR acquisition_effort_hours >= 0),
  ad_spend_inr numeric(12,2) DEFAULT 0 CHECK (ad_spend_inr >= 0),
  row_hash text NOT NULL, source_file text NOT NULL,
  first_loaded_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS raw.auxen_projects (
  project_id text PRIMARY KEY,
  lead_id text REFERENCES raw.auxen_leads(lead_id),
  client_id text,
  service_type text NOT NULL, start_date date, delivery_date date,
  revenue_inr numeric(12,2) NOT NULL,
  payment_status text CHECK (payment_status IN ('paid','partial','pending')),
  estimated_hours numeric(8,2), actual_hours numeric(8,2),
  repeat_client boolean,
  row_hash text NOT NULL, source_file text NOT NULL,
  first_loaded_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS raw.auxen_project_costs (
  project_id text PRIMARY KEY REFERENCES raw.auxen_projects(project_id),
  software_cost_inr numeric(12,2), hosting_cost_inr numeric(12,2), api_cost_inr numeric(12,2),
  contractor_cost_inr numeric(12,2), misc_cost_inr numeric(12,2),
  row_hash text NOT NULL, source_file text NOT NULL,
  first_loaded_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS raw.auxen_posts (
  post_id text PRIMARY KEY, publish_datetime timestamp NOT NULL,
  format text NOT NULL, style_variant text, experiment_id text, topic text, cta_type text, has_offer boolean,
  instagram_media_id text, reach integer, likes integer, comments integer, saves integer, shares integer, profile_visits integer,
  row_hash text NOT NULL, source_file text NOT NULL,
  first_loaded_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS raw.retail_transactions (            -- keeps EVERY source line; nothing deleted in raw
  line_id bigserial PRIMARY KEY,
  invoice_no text NOT NULL, stock_code text, description text, quantity integer,
  invoice_ts timestamp, unit_price numeric(12,4), customer_id text, country text,
  source_sheet text, source_file text, loaded_at timestamptz NOT NULL DEFAULT now()
);
-- optional (Phase 6): raw.ig_media, raw.ig_media_insights, raw.ga4_daily_channel (same definitions as v1)
// Presentation defaults shared by every adapter: Databricks products (badges + legend) and the medallion swimlanes.
// An adapter may pass its own lanes; these cover the usual lakehouse layout (bronze → silver → gold → ML + Lakebase).
import type { ErLane, ErProduct } from "./types";

export const PRODUCTS: Record<string, ErProduct> = {
  "unity-catalog": { key: "unity-catalog", label: "Unity Catalog", role: "Governed tables, comments, permissions and lineage for every analytical layer" },
  "delta-lake": { key: "delta-lake", label: "Delta Lake", role: "Open table format of the medallion layers" },
  lakebase: { key: "lakebase", label: "Lakebase", role: "Managed Postgres for the app's transactional state and audit trail" },
  mlflow: { key: "mlflow", label: "MLflow", role: "Experiments, registered models in Unity Catalog and their explainability outputs" },
  genie: { key: "genie", label: "Genie", role: "Natural-language questions over governed views and KPI semantics" },
  "databricks-apps": { key: "databricks-apps", label: "Databricks Apps", role: "The app itself: reads governed views, writes only its own state" },
  databricks: { key: "databricks", label: "Databricks", role: "The platform boundary" },
  snowflake: { key: "snowflake", label: "Snowflake", role: "External governed data foundation (read in place)" },
};

/** Products the legend explains, in order. */
export const LEGEND_PRODUCTS = ["unity-catalog", "delta-lake", "lakebase", "mlflow", "genie", "databricks-apps"];

export const MEDALLION_LANES: ErLane[] = [
  { id: "bronze", title: "Bronze", tag: "raw feeds", hue: 22, sat: 78, products: ["unity-catalog", "delta-lake"],
    meaning: "Feeds as landed, before any conformance", storage: "Unity Catalog Delta tables" },
  { id: "silver", title: "Silver", tag: "conformed", hue: 214, sat: 22, products: ["unity-catalog", "delta-lake"],
    meaning: "Conformed reference dimensions, bridges and history", storage: "Unity Catalog Delta tables" },
  { id: "gold", title: "Gold", tag: "decision", hue: 40, sat: 88, products: ["unity-catalog", "delta-lake"],
    meaning: "Decision-ready facts and governed data products", storage: "Unity Catalog Delta tables + Genie views" },
  { id: "ml", title: "ML explainability", tag: "models", hue: 6, sat: 76, products: ["unity-catalog", "mlflow"],
    meaning: "Model cards, coefficients, SHAP and driver bridges", storage: "Unity Catalog tables; models in MLflow / UC" },
  { id: "lakebase", title: "Lakebase", tag: "operational", hue: 183, sat: 70, products: ["lakebase"],
    meaning: "The app's own transactional state and hash-chained audit", storage: "Lakebase Postgres (local SQLite when offline)" },
];

/** A lane for a layer the defaults do not know (kept neutral so it never looks like a status colour). */
export function fallbackLane(id: string): ErLane {
  return { id, title: id.charAt(0).toUpperCase() + id.slice(1), tag: "layer", hue: 220, sat: 10, products: ["unity-catalog"],
    meaning: "", storage: "" };
}

import axios from "axios";

const BASE_URL = import.meta.env.VITE_API_URL || "/api/v1";

const client = axios.create({
  baseURL: BASE_URL,
  headers: { "Content-Type": "application/json" },
  timeout: 60_000,   // Bedrock can be slow on cold start
});

client.interceptors.request.use((config) => {
  const token = localStorage.getItem("token");
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

// Normalise error shapes from FastAPI
client.interceptors.response.use(
  (r) => r,
  (err) => {
    const detail = err.response?.data?.detail;
    const message =
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
        ? detail.map((d) => d.msg).join("; ")
        : err.message || "An unexpected error occurred.";
    return Promise.reject(new Error(message));
  }
);

export const checkInteraction = (drugA, drugB, patientContext = null) =>
  client
    .post("/check-interaction", { drug_a: drugA, drug_b: drugB, patient_context: patientContext })
    .then((r) => r.data);

export const searchDrugs = (q) =>
  client.get("/drugs/search", { params: { q } }).then((r) => r.data);

export const getHistory = ({ skip = 0, limit = 20, drug = null, severity = null } = {}) =>
  client
    .get("/history", { params: { skip, limit, ...(drug && { drug }), ...(severity && { severity }) } })
    .then((r) => r.data);

export const getHealth = () =>
  client.get("/health").then((r) => r.data);

export default client;

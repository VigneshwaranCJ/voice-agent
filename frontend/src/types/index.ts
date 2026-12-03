export interface User {
  id: string
  email: string
  full_name: string
  role: 'platform_admin' | 'tenant_admin' | 'tenant_agent'
  tenant_id: string | null
  tenant_name: string | null
}

export interface Tenant { id: string; name: string; slug: string; industry: string; is_active: boolean; created_at: string }

export interface AgentConfig {
  id?: string
  version?: number
  created_at?: string
  persona_name: string
  personality: string
  system_instructions: string
  greeting: Record<string, string>
  enabled_tools: string[]
  workflows: Record<string, unknown>
  escalation_policy: Record<string, unknown>
  llm_settings: Record<string, unknown>
}

export interface Agent {
  id: string
  tenant_id: string
  name: string
  industry: string
  default_language: string
  languages: string[]
  public_widget_enabled: boolean
  is_active: boolean
  created_at: string
  config?: AgentConfig | null
}

export interface ToolInfo { name: string; description: string; industry: string; requires_confirmation: boolean; is_write: boolean }

export interface KnowledgeDoc {
  id: string; agent_id: string | null; title: string; source_type: string; filename: string | null
  status: string; error: string | null; chunk_count: number; created_at: string
}

export interface Conversation {
  id: string; agent_id: string; channel: string; status: string; language: string | null
  languages_used: string[]; intents: string[]; summary: string | null; resolved: boolean | null
  created_at: string; ended_at: string | null
  /** Tokens of this platform's LLM requests for the conversation (replies + analysis), when the provider reported them. */
  total_tokens?: number | null
  /** The caller's own post-call rating, 1-5 (null until rated). */
  satisfaction?: number | null
  /** From the post-call analyst, once it has analysed the conversation. */
  sentiment?: Sentiment | null; sentiment_score?: number | null; outcome?: string | null; needs_human?: boolean
}

export type Sentiment = 'positive' | 'neutral' | 'negative' | 'mixed'

/** The post-call analyst's findings. Only status "done" carries them; the other statuses explain why not. */
export interface Analysis {
  status: 'done' | 'failed' | 'not_configured' | 'skipped'
  sentiment: Sentiment | null; sentiment_score: number | null; sentiment_trend: 'improving' | 'steady' | 'worsening' | null
  /** Who judged the sentiment: the LLM's model name, or the local classifier (IndicBERTv2-alpha-SentimentClassification). */
  sentiment_source: string | null
  emotions: string[]; outcome: string | null; resolved: boolean | null; summary: string | null; topics: string[]
  key_quotes: string[]; follow_ups: { action: string; priority: 'low' | 'normal' | 'high' }[]; needs_human: boolean
  agent_issues: string[]; checks: string[]; escalation_id: string | null; attempts: number; model: string | null
  error: string | null; updated_at: string
}

/** Token counts; null when the provider didn't report them (never shown as 0). */
export interface TokenCounts {
  requests: number; unreported: number
  prompt_tokens: number | null; completion_tokens: number | null; total_tokens: number | null
  reasoning_tokens: number | null; cached_tokens: number | null
  /** Rupees at the configured prices; null when prices aren't set or no counts were reported. */
  cost_inr: number | null
}
/** LLM prices from the backend's LLM_PRICE_* settings, or null when not configured. */
export interface Pricing { currency: 'INR'; input_per_million: number; output_per_million: number }
/** A call's token usage: totals, per purpose ("reply" = the agent's answers, "analysis" = post-call analyst). */
export interface Usage extends TokenCounts { by_purpose: Record<string, TokenCounts>; models: string[]; pricing: Pricing | null }

export const SENTIMENT_TONE: Record<Sentiment, 'green' | 'gray' | 'red' | 'amber'> = {
  positive: 'green', neutral: 'gray', negative: 'red', mixed: 'amber',
}

export interface Message { id: string; role: string; content: string; language: string | null; interrupted: boolean; meta: Record<string, unknown>; created_at: string }

export const LANGUAGES: Record<string, string> = {
  'en-IN': 'English', 'ta-IN': 'Tamil', 'hi-IN': 'Hindi', 'te-IN': 'Telugu', 'kn-IN': 'Kannada',
  'ml-IN': 'Malayalam', 'bn-IN': 'Bengali', 'mr-IN': 'Marathi', 'gu-IN': 'Gujarati', 'pa-IN': 'Punjabi', 'od-IN': 'Odia',
}

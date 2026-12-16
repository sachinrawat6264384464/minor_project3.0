export interface User {
  id: string;
  email: string;
  full_name?: string;
  is_active: boolean;
  created_at: string;
}

export interface Project {
  id: string;
  title: string;
  description?: string;
  research_topic: string;
  primary_question?: string;
  user_id: string;
  paper_count?: number;
  created_at: string;
  updated_at: string;
}

export interface Paper {
  id: string;
  project_id: string;
  doi?: string;
  title: string;
  abstract?: string;
  authors: string[];
  year?: number;
  publication_year?: number;
  venue?: string;
  journal_name?: string;
  publisher?: string;
  citation_count?: number;
  source_url?: string;
  landing_page_url?: string;
  pdf_url?: string;
  is_open_access: boolean;
  open_access_status?: string;
  verification_status?: string;
  metadata_source?: string;
  doi_metadata?: Record<string, any>;
  ingestion_status: 'PENDING' | 'PROCESSING' | 'INDEXED' | 'FAILED';
  error_message?: string;
  extracted_findings?: Record<string, any>;
  created_at: string;
  updated_at?: string;
}

export interface DOISourceCheck {
  source: string;
  status: string;
  checked_at: string;
  detail?: string | null;
}

export interface DOIAccessInfo {
  doi_resolver_url: string;
  view_original_paper_url: string;
  publisher_page_url: string;
  pdf_url?: string | null;
  can_read_pdf: boolean;
  is_open_access: boolean;
  open_access_status: string;
  oa_status?: string | null;
  host_type?: string | null;
  license?: string | null;
  legal_access_note: string;
}

export interface DOIResolvedPaper {
  doi: string;
  doi_url: string;
  doi_registered: boolean;
  verification_status: 'verified' | 'partial' | 'unverified' | string;
  metadata_source: string;
  title?: string | null;
  authors: string[];
  abstract?: string | null;
  publisher?: string | null;
  journal_name?: string | null;
  publication_date?: string | null;
  publication_year?: number | null;
  volume?: string | null;
  issue?: string | null;
  page_numbers?: string | null;
  issn: string[];
  citation_count: number;
  references_count: number;
  landing_page_url: string;
  registration_metadata: Record<string, any>;
  retraction_status: string;
  retraction_detail?: string | null;
  sources_checked: DOISourceCheck[];
  verified_at: string;
  verification_disclaimer: string;
  access: DOIAccessInfo;
}

export interface DOISaveResponse {
  paper: Paper;
  already_exists: boolean;
  pdf_imported: boolean;
  chunks_created: number;
  message: string;
}

export interface UploadedFileItem {
  id: string;
  project_id: string;
  user_id: string;
  paper_id?: string | null;
  filename: string;
  title: string;
  notes?: string | null;
  file_type: string;
  mime_type?: string | null;
  file_size: number;
  status: 'UPLOADED' | 'INDEXING' | 'SAVED_TO_WORKSPACE' | 'FAILED' | string;
  error_message?: string | null;
  chunks_count: number;
  created_at: string;
  updated_at?: string | null;
}

export interface SaveUploadsResponse {
  saved_count: number;
  papers: Paper[];
  uploads: UploadedFileItem[];
}

export interface Citation {
  paper_id: string;
  title: string;
  year?: number;
  doi?: string;
  page_number?: number;
  paragraph_number?: number;
  section_name?: string;
  excerpt: string;
}

export interface Message {
  id: string;
  conversation_id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  citations: Citation[];
  created_at: string;
}

export interface EvidenceItem {
  id: string;
  paper_title: string;
  page_number?: string;
  excerpt: string;
  evidence_type: 'SUPPORTING' | 'CONTRADICTING';
  is_explicit: 'EXPLICIT' | 'INFERRED';
}

export interface CandidateGap {
  id: string;
  title: string;
  category: string;
  description: string;
  confidence_score: number;
  evidence_strength: 'HIGH' | 'MEDIUM' | 'LOW';
  potential_question?: string;
  suggested_experiment?: string;
  evidence_items: EvidenceItem[];
}

export interface GapAnalysis {
  id: string;
  project_id: string;
  topic: string;
  status: 'RUNNING' | 'COMPLETED' | 'FAILED';
  progress: number;
  summary?: string;
  candidate_gaps: CandidateGap[];
  created_at: string;
}

export interface PaperComparisonResult {
  paper_id: string;
  title: string;
  authors: string[];
  year?: number;
  objective: string;
  methodology: string;
  dataset: string;
  evaluation_metrics: string;
  results: string;
  limitations: string;
  future_work: string;
}

export type FieldExtractionStatus = 'found' | 'not_found' | 'uncertain';
export type AnalysisRunStatus = 'NOT_STARTED' | 'PROCESSING' | 'COMPLETED' | 'PARTIAL' | 'FAILED';

export interface ExtractionEvidence {
  quote: string;
  page_number: number;
  original_section?: string | null;
  normalized_section?: string | null;
  chunk_id: string;
}

export interface ExtractedField {
  status: FieldExtractionStatus;
  text?: string | null;
  items: string[];
  evidence: ExtractionEvidence[];
  confidence?: number | null;
}

export interface PaperExtractionData {
  paper_id: string;
  extraction_version: string;
  extraction_status: AnalysisRunStatus;
  provider_used?: string | null;
  model_used?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  objective: ExtractedField;
  problem_statement: ExtractedField;
  methodology: ExtractedField;
  models_algorithms: ExtractedField;
  datasets: ExtractedField;
  evaluation_metrics: ExtractedField;
  results: ExtractedField;
  limitations: ExtractedField;
  future_work: ExtractedField;
}

export interface PaperAnalysisResponse {
  id?: string | null;
  paper_id: string;
  project_id: string;
  status: AnalysisRunStatus;
  extraction_version: string;
  provider_used?: string | null;
  model_used?: string | null;
  extraction_data?: PaperExtractionData | null;
  error_message?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface ExtractionTriggerResponse {
  analysis_id: string;
  paper_id: string;
  status: AnalysisRunStatus;
  extraction_version: string;
  message: string;
}

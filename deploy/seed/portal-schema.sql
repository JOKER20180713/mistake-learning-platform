--
-- PostgreSQL database dump
--

\restrict uNfcSG0IxU6ugUzYT8XjhIbwguhmwzhPWcalh5RWH9OWEbw0ebOmgGGX5z3cRaJ

-- Dumped from database version 17.11
-- Dumped by pg_dump version 17.11

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET transaction_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: formal; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA formal;


--
-- Name: review; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA review;


--
-- Name: virtual; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA virtual;


--
-- Name: bump_question_bank_candidate_cache_version(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.bump_question_bank_candidate_cache_version() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
        BEGIN
            INSERT INTO question_bank_cache_versions (cache_name, version, updated_at)
            VALUES ('paper_generation_candidates', 2, CURRENT_TIMESTAMP)
            ON CONFLICT (cache_name) DO UPDATE SET
                version=question_bank_cache_versions.version + 1,
                updated_at=CURRENT_TIMESTAMP;
            RETURN NULL;
        END;
        $$;


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: ai_teacher_task_books; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ai_teacher_task_books (
    id bigint NOT NULL,
    task_id bigint NOT NULL,
    student_id bigint NOT NULL,
    student_name text,
    practice_book_id bigint NOT NULL,
    title text,
    qids_json text DEFAULT '[]'::text NOT NULL,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: ai_teacher_task_books; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.ai_teacher_task_books AS
 SELECT id,
    task_id,
    student_id,
    student_name,
    practice_book_id,
    title,
    qids_json,
    created_at
   FROM public.ai_teacher_task_books;


--
-- Name: ai_teacher_tasks; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ai_teacher_tasks (
    id bigint NOT NULL,
    teacher_id bigint NOT NULL,
    class_id bigint,
    subject_id bigint,
    title text NOT NULL,
    task_type text,
    scope text,
    practice_mode text,
    question_mode text,
    status text DEFAULT 'published'::text NOT NULL,
    kp_uids_json text DEFAULT '[]'::text NOT NULL,
    student_ids_json text DEFAULT '[]'::text NOT NULL,
    config_json text DEFAULT '{}'::text NOT NULL,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: ai_teacher_tasks; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.ai_teacher_tasks AS
 SELECT id,
    teacher_id,
    class_id,
    subject_id,
    title,
    task_type,
    scope,
    practice_mode,
    question_mode,
    status,
    kp_uids_json,
    student_ids_json,
    config_json,
    created_at,
    updated_at
   FROM public.ai_teacher_tasks;


--
-- Name: analytics_class_chapter_mastery; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.analytics_class_chapter_mastery (
    class_id bigint NOT NULL,
    chapter_id bigint NOT NULL,
    avg_mastery double precision,
    last_updated text DEFAULT CURRENT_TIMESTAMP,
    student_count integer DEFAULT 0 NOT NULL
);


--
-- Name: analytics_class_chapter_mastery; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.analytics_class_chapter_mastery AS
 SELECT class_id,
    chapter_id,
    avg_mastery,
    last_updated
   FROM public.analytics_class_chapter_mastery;


--
-- Name: analytics_class_knowledge_mastery; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.analytics_class_knowledge_mastery (
    class_id bigint NOT NULL,
    knowledge_point_id bigint NOT NULL,
    avg_mastery double precision NOT NULL
);


--
-- Name: analytics_class_knowledge_mastery; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.analytics_class_knowledge_mastery AS
 SELECT class_id,
    knowledge_point_id,
    avg_mastery
   FROM public.analytics_class_knowledge_mastery;


--
-- Name: analytics_class_section_mastery; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.analytics_class_section_mastery (
    class_id bigint NOT NULL,
    section_id bigint NOT NULL,
    avg_mastery double precision,
    last_updated text DEFAULT CURRENT_TIMESTAMP,
    student_count integer DEFAULT 0 NOT NULL
);


--
-- Name: analytics_class_section_mastery; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.analytics_class_section_mastery AS
 SELECT class_id,
    section_id,
    avg_mastery,
    last_updated
   FROM public.analytics_class_section_mastery;


--
-- Name: analytics_class_textbook_mastery; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.analytics_class_textbook_mastery (
    class_id bigint NOT NULL,
    book_id bigint NOT NULL,
    avg_mastery double precision,
    last_updated text DEFAULT CURRENT_TIMESTAMP,
    student_count integer DEFAULT 0 NOT NULL
);


--
-- Name: analytics_class_textbook_mastery; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.analytics_class_textbook_mastery AS
 SELECT class_id,
    book_id,
    avg_mastery,
    last_updated
   FROM public.analytics_class_textbook_mastery;


--
-- Name: analytics_demo_student_sessions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.analytics_demo_student_sessions (
    demo_student_id bigint NOT NULL,
    template_student_id bigint NOT NULL,
    account_username text,
    session_key text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    last_used_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: analytics_demo_student_sessions; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.analytics_demo_student_sessions AS
 SELECT demo_student_id,
    template_student_id,
    account_username,
    session_key,
    created_at,
    last_used_at
   FROM public.analytics_demo_student_sessions;


--
-- Name: analytics_student_chapter_mastery; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.analytics_student_chapter_mastery (
    student_id bigint NOT NULL,
    chapter_id bigint NOT NULL,
    mastery_score double precision DEFAULT 0.0,
    last_updated text DEFAULT CURRENT_TIMESTAMP,
    practice_count integer DEFAULT 0 NOT NULL,
    weak_count integer DEFAULT 0 NOT NULL
);


--
-- Name: analytics_student_chapter_mastery; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.analytics_student_chapter_mastery AS
 SELECT student_id,
    chapter_id,
    mastery_score,
    last_updated
   FROM public.analytics_student_chapter_mastery;


--
-- Name: analytics_student_knowledge_mastery; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.analytics_student_knowledge_mastery (
    student_id bigint NOT NULL,
    knowledge_point_id bigint NOT NULL,
    mastery_score double precision DEFAULT 0.0,
    last_practiced text,
    practice_count bigint DEFAULT 0
);


--
-- Name: analytics_student_knowledge_mastery; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.analytics_student_knowledge_mastery AS
 SELECT student_id,
    knowledge_point_id,
    mastery_score,
    last_practiced,
    practice_count
   FROM public.analytics_student_knowledge_mastery;


--
-- Name: analytics_student_knowledge_question_results; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.analytics_student_knowledge_question_results (
    student_id bigint NOT NULL,
    knowledge_point_id bigint NOT NULL,
    question_id text NOT NULL,
    sub_weight double precision NOT NULL,
    score double precision,
    source text,
    assigned_at text DEFAULT CURRENT_TIMESTAMP,
    last_updated text DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: analytics_student_knowledge_question_results; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.analytics_student_knowledge_question_results AS
 SELECT student_id,
    knowledge_point_id,
    question_id,
    sub_weight,
    score,
    source,
    assigned_at,
    last_updated
   FROM public.analytics_student_knowledge_question_results;


--
-- Name: analytics_student_knowledge_question_summary; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.analytics_student_knowledge_question_summary (
    student_id bigint NOT NULL,
    knowledge_point_id bigint NOT NULL,
    eff_weight double precision DEFAULT 0.0,
    last_updated text DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: analytics_student_knowledge_question_summary; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.analytics_student_knowledge_question_summary AS
 SELECT student_id,
    knowledge_point_id,
    eff_weight,
    last_updated
   FROM public.analytics_student_knowledge_question_summary;


--
-- Name: analytics_student_rank_snapshots; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.analytics_student_rank_snapshots (
    id bigint NOT NULL,
    snapshot_name text NOT NULL,
    student_id bigint NOT NULL,
    student_name text,
    class_id bigint NOT NULL,
    grade_id bigint NOT NULL,
    subject_id bigint,
    subject_name text,
    exam_id bigint,
    score double precision NOT NULL,
    class_rank bigint,
    grade_rank bigint,
    level text,
    class_size bigint,
    grade_size bigint,
    created_at text DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: analytics_student_rank_snapshots; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.analytics_student_rank_snapshots AS
 SELECT id,
    snapshot_name,
    student_id,
    student_name,
    class_id,
    grade_id,
    subject_id,
    subject_name,
    exam_id,
    score,
    class_rank,
    grade_rank,
    level,
    class_size,
    grade_size,
    created_at
   FROM public.analytics_student_rank_snapshots;


--
-- Name: analytics_student_section_mastery; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.analytics_student_section_mastery (
    student_id bigint NOT NULL,
    section_id bigint NOT NULL,
    mastery_score double precision DEFAULT 0.0,
    last_updated text DEFAULT CURRENT_TIMESTAMP,
    practice_count integer DEFAULT 0 NOT NULL,
    weak_count integer DEFAULT 0 NOT NULL
);


--
-- Name: analytics_student_section_mastery; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.analytics_student_section_mastery AS
 SELECT student_id,
    section_id,
    mastery_score,
    last_updated
   FROM public.analytics_student_section_mastery;


--
-- Name: analytics_student_textbook_mastery; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.analytics_student_textbook_mastery (
    student_id bigint NOT NULL,
    book_id bigint NOT NULL,
    mastery_score double precision DEFAULT 0.0,
    last_updated text DEFAULT CURRENT_TIMESTAMP,
    practice_count integer DEFAULT 0 NOT NULL,
    weak_count integer DEFAULT 0 NOT NULL
);


--
-- Name: analytics_student_textbook_mastery; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.analytics_student_textbook_mastery AS
 SELECT student_id,
    book_id,
    mastery_score,
    last_updated
   FROM public.analytics_student_textbook_mastery;


--
-- Name: curriculum_knowledge_points; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.curriculum_knowledge_points (
    id bigint NOT NULL,
    name text NOT NULL,
    parent_id bigint,
    subject_id bigint NOT NULL,
    grade_id bigint NOT NULL,
    difficulty_level bigint DEFAULT 1,
    href text
);


--
-- Name: curriculum_knowledge_points; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.curriculum_knowledge_points AS
 SELECT id,
    name,
    parent_id,
    subject_id,
    grade_id,
    difficulty_level,
    href
   FROM public.curriculum_knowledge_points;


--
-- Name: curriculum_subjects; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.curriculum_subjects (
    id bigint NOT NULL,
    name text NOT NULL,
    description text
);


--
-- Name: curriculum_subjects; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.curriculum_subjects AS
 SELECT id,
    name,
    description
   FROM public.curriculum_subjects;


--
-- Name: curriculum_textbook_chapters; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.curriculum_textbook_chapters (
    id bigint NOT NULL,
    book_id bigint NOT NULL,
    name text NOT NULL,
    order_num bigint
);


--
-- Name: curriculum_textbook_chapters; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.curriculum_textbook_chapters AS
 SELECT id,
    book_id,
    name,
    order_num
   FROM public.curriculum_textbook_chapters;


--
-- Name: curriculum_textbook_section_knowledge_points; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.curriculum_textbook_section_knowledge_points (
    section_id bigint NOT NULL,
    knowledge_point_id bigint NOT NULL,
    weight double precision DEFAULT 1.0
);


--
-- Name: curriculum_textbook_section_knowledge_points; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.curriculum_textbook_section_knowledge_points AS
 SELECT section_id,
    knowledge_point_id,
    weight
   FROM public.curriculum_textbook_section_knowledge_points;


--
-- Name: curriculum_textbook_sections; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.curriculum_textbook_sections (
    id bigint NOT NULL,
    chapter_id bigint NOT NULL,
    name text NOT NULL,
    order_num bigint
);


--
-- Name: curriculum_textbook_sections; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.curriculum_textbook_sections AS
 SELECT id,
    chapter_id,
    name,
    order_num
   FROM public.curriculum_textbook_sections;


--
-- Name: curriculum_textbooks; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.curriculum_textbooks (
    id bigint NOT NULL,
    subject_id bigint NOT NULL,
    grade_id bigint NOT NULL,
    name text NOT NULL,
    edition text,
    publisher text,
    version text,
    created_at text DEFAULT CURRENT_TIMESTAMP,
    updated_at text DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: curriculum_textbooks; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.curriculum_textbooks AS
 SELECT id,
    subject_id,
    grade_id,
    name,
    edition,
    publisher,
    version,
    created_at,
    updated_at
   FROM public.curriculum_textbooks;


--
-- Name: identity_accounts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.identity_accounts (
    id bigint NOT NULL,
    account_type text DEFAULT 'student'::text NOT NULL,
    account_key text NOT NULL,
    phone text,
    password_hash text NOT NULL,
    student_bind_key text,
    student_id bigint,
    teacher_id bigint,
    status text DEFAULT 'active'::text NOT NULL,
    created_at text,
    updated_at text,
    last_login_at text
);


--
-- Name: identity_accounts; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.identity_accounts AS
 SELECT id,
    account_type,
    account_key,
    phone,
    password_hash,
    student_bind_key,
    student_id,
    teacher_id,
    status,
    created_at,
    updated_at,
    last_login_at
   FROM public.identity_accounts;


--
-- Name: identity_naming_conventions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.identity_naming_conventions (
    id bigint NOT NULL,
    rule_code text NOT NULL,
    rule_category text NOT NULL,
    target_type text NOT NULL,
    naming_pattern text NOT NULL,
    convention text NOT NULL,
    examples text,
    anti_examples text,
    rationale text,
    status text DEFAULT 'active'::text NOT NULL,
    sort_order bigint DEFAULT 0 NOT NULL,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: identity_naming_conventions; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.identity_naming_conventions AS
 SELECT id,
    rule_code,
    rule_category,
    target_type,
    naming_pattern,
    convention,
    examples,
    anti_examples,
    rationale,
    status,
    sort_order,
    created_at,
    updated_at
   FROM public.identity_naming_conventions;


--
-- Name: identity_wechat_accounts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.identity_wechat_accounts (
    id bigint NOT NULL,
    phone text,
    openid text,
    student_id bigint,
    created_at text,
    updated_at text,
    last_login_at text,
    last_phone_at text
);


--
-- Name: identity_wechat_accounts; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.identity_wechat_accounts AS
 SELECT id,
    phone,
    openid,
    student_id,
    created_at,
    updated_at,
    last_login_at,
    last_phone_at
   FROM public.identity_wechat_accounts;


--
-- Name: learning_data_migrations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learning_data_migrations (
    migration_key text NOT NULL,
    status text NOT NULL,
    affected_rows bigint DEFAULT 0 NOT NULL,
    detail text,
    completed_at text DEFAULT (CURRENT_TIMESTAMP)::text NOT NULL
);


--
-- Name: learning_data_migrations; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.learning_data_migrations AS
 SELECT migration_key,
    status,
    affected_rows,
    detail,
    completed_at
   FROM public.learning_data_migrations;


--
-- Name: learning_exam_questions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learning_exam_questions (
    id bigint NOT NULL,
    exam_id bigint NOT NULL,
    question_id bigint NOT NULL,
    question_order bigint NOT NULL,
    score double precision NOT NULL
);


--
-- Name: learning_exam_questions; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.learning_exam_questions AS
 SELECT id,
    exam_id,
    question_id,
    question_order,
    score
   FROM public.learning_exam_questions;


--
-- Name: learning_exam_types; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learning_exam_types (
    id bigint NOT NULL,
    type_key text,
    created_at text DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: learning_exam_types; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.learning_exam_types AS
 SELECT id,
    type_key,
    created_at
   FROM public.learning_exam_types;


--
-- Name: learning_exams; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learning_exams (
    id bigint NOT NULL,
    exam_name text NOT NULL,
    class_id bigint NOT NULL,
    grade_id bigint,
    subject_id bigint NOT NULL,
    term_no bigint,
    exam_order bigint,
    exam_type_id bigint,
    school_id bigint,
    exam_time text,
    duration bigint,
    total_score double precision,
    status text,
    created_at text DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: learning_exams; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.learning_exams AS
 SELECT id,
    exam_name,
    class_id,
    grade_id,
    subject_id,
    term_no,
    exam_order,
    exam_type_id,
    school_id,
    exam_time,
    duration,
    total_score,
    status,
    created_at
   FROM public.learning_exams;


--
-- Name: learning_mistake_book_items; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learning_mistake_book_items (
    id bigint NOT NULL,
    mistake_id bigint NOT NULL,
    qid text NOT NULL,
    parent_qid text,
    item_key text,
    label text,
    question_no text,
    paper_id text,
    paper_question_no text,
    item_type text,
    question_id bigint,
    created_at text
);


--
-- Name: learning_mistake_book_items; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.learning_mistake_book_items AS
 SELECT id,
    mistake_id,
    qid,
    parent_qid,
    item_key,
    label,
    question_no,
    paper_id,
    paper_question_no,
    item_type,
    question_id,
    created_at
   FROM public.learning_mistake_book_items;


--
-- Name: learning_mistake_books; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learning_mistake_books (
    id bigint NOT NULL,
    student_id bigint NOT NULL,
    category text,
    subject_text text,
    term_text text,
    name text NOT NULL,
    source text,
    status text,
    assigned_date text,
    created_at text DEFAULT CURRENT_TIMESTAMP,
    updated_at text DEFAULT CURRENT_TIMESTAMP,
    term_no bigint
);


--
-- Name: learning_mistake_books; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.learning_mistake_books AS
 SELECT id,
    student_id,
    category,
    subject_text,
    term_text,
    name,
    source,
    status,
    assigned_date,
    created_at,
    updated_at,
    term_no
   FROM public.learning_mistake_books;


--
-- Name: learning_practice_book_items; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learning_practice_book_items (
    id bigint NOT NULL,
    book_id bigint NOT NULL,
    ord bigint NOT NULL,
    qid text NOT NULL,
    qtype text DEFAULT ''::text,
    src text DEFAULT ''::text,
    paper_id text
);


--
-- Name: learning_practice_book_items; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.learning_practice_book_items AS
 SELECT id,
    book_id,
    ord,
    qid,
    qtype,
    src,
    paper_id
   FROM public.learning_practice_book_items;


--
-- Name: learning_practice_books; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learning_practice_books (
    id bigint NOT NULL,
    student_id bigint NOT NULL,
    category text NOT NULL,
    subject text NOT NULL,
    term text DEFAULT ''::text,
    name text NOT NULL,
    source text NOT NULL,
    status text DEFAULT '未复习'::text NOT NULL,
    created_at text DEFAULT CURRENT_TIMESTAMP,
    term_no bigint
);


--
-- Name: learning_practice_books; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.learning_practice_books AS
 SELECT id,
    student_id,
    category,
    subject,
    term,
    name,
    source,
    status,
    created_at,
    term_no
   FROM public.learning_practice_books;


--
-- Name: learning_practice_sessions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learning_practice_sessions (
    id bigint NOT NULL,
    student_id bigint NOT NULL,
    subject text DEFAULT '数学'::text NOT NULL,
    source_type text NOT NULL,
    source_name text NOT NULL,
    practiced_at text NOT NULL,
    total_questions bigint DEFAULT 0 NOT NULL,
    correct_questions bigint DEFAULT 0 NOT NULL,
    wrong_questions bigint DEFAULT 0 NOT NULL,
    unanswered_questions bigint DEFAULT 0 NOT NULL,
    duration_seconds bigint DEFAULT 0 NOT NULL,
    entry_method text DEFAULT 'manual'::text NOT NULL,
    source_ref text,
    practice_book_id bigint,
    plan_task_id bigint,
    notes text,
    created_at text DEFAULT (CURRENT_TIMESTAMP)::text NOT NULL,
    updated_at text DEFAULT (CURRENT_TIMESTAMP)::text NOT NULL,
    content_key text
);


--
-- Name: learning_practice_sessions; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.learning_practice_sessions AS
 SELECT id,
    student_id,
    subject,
    source_type,
    source_name,
    practiced_at,
    total_questions,
    correct_questions,
    wrong_questions,
    unanswered_questions,
    duration_seconds,
    entry_method,
    source_ref,
    practice_book_id,
    plan_task_id,
    notes,
    created_at,
    updated_at,
    content_key
   FROM public.learning_practice_sessions;


--
-- Name: learning_student_exam_question_results; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learning_student_exam_question_results (
    id bigint NOT NULL,
    record_id bigint NOT NULL,
    exam_question_id bigint NOT NULL,
    student_answer text,
    score_obtained double precision NOT NULL,
    is_correct bigint NOT NULL,
    time_spent bigint
);


--
-- Name: learning_student_exam_question_results; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.learning_student_exam_question_results AS
 SELECT id,
    record_id,
    exam_question_id,
    student_answer,
    score_obtained,
    is_correct,
    time_spent
   FROM public.learning_student_exam_question_results;


--
-- Name: learning_student_exam_records; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learning_student_exam_records (
    id bigint NOT NULL,
    student_id bigint NOT NULL,
    exam_id bigint NOT NULL,
    total_score double precision NOT NULL,
    start_time text,
    end_time text,
    is_completed bigint DEFAULT 0
);


--
-- Name: learning_student_exam_records; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.learning_student_exam_records AS
 SELECT id,
    student_id,
    exam_id,
    total_score,
    start_time,
    end_time,
    is_completed
   FROM public.learning_student_exam_records;


--
-- Name: learning_student_paper_mistake_items; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learning_student_paper_mistake_items (
    id bigint NOT NULL,
    student_id bigint NOT NULL,
    paper_id text NOT NULL,
    paper_title text,
    subject text,
    mistake_book_id bigint,
    question_qid text NOT NULL,
    question_id bigint,
    parent_qid text,
    item_key text NOT NULL,
    item_label text,
    question_no text,
    item_type text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: learning_student_paper_mistake_items; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.learning_student_paper_mistake_items AS
 SELECT id,
    student_id,
    paper_id,
    paper_title,
    subject,
    mistake_book_id,
    question_qid,
    question_id,
    parent_qid,
    item_key,
    item_label,
    question_no,
    item_type,
    created_at,
    updated_at
   FROM public.learning_student_paper_mistake_items;


--
-- Name: learning_student_paper_practice_records; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learning_student_paper_practice_records (
    id bigint NOT NULL,
    student_id bigint NOT NULL,
    paper_id text NOT NULL,
    paper_title text,
    subject text,
    practice_count bigint DEFAULT 0 NOT NULL,
    last_practiced_at text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: learning_student_paper_practice_records; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.learning_student_paper_practice_records AS
 SELECT id,
    student_id,
    paper_id,
    paper_title,
    subject,
    practice_count,
    last_practiced_at,
    created_at,
    updated_at
   FROM public.learning_student_paper_practice_records;


--
-- Name: learning_student_question_attempts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learning_student_question_attempts (
    id bigint NOT NULL,
    student_id bigint NOT NULL,
    paper_id text,
    question_id text NOT NULL,
    sub_question text DEFAULT ''::text NOT NULL,
    attempt_no bigint NOT NULL,
    is_correct bigint NOT NULL,
    created_at text NOT NULL,
    answer text,
    source text DEFAULT 'real_paper'::text NOT NULL,
    mistake_book_id bigint,
    submit_batch_id text,
    scene_type text,
    judgement_state text
);


--
-- Name: learning_student_question_attempts; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.learning_student_question_attempts AS
 SELECT id,
    student_id,
    paper_id,
    question_id,
    sub_question,
    attempt_no,
    is_correct,
    created_at,
    answer,
    source,
    mistake_book_id,
    submit_batch_id,
    scene_type
   FROM public.learning_student_question_attempts;


--
-- Name: learning_student_question_pool; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learning_student_question_pool (
    student_id bigint NOT NULL,
    question_id bigint NOT NULL,
    source text DEFAULT 'manual'::text,
    status text DEFAULT 'active'::text,
    base_weight double precision,
    added_at text DEFAULT CURRENT_TIMESTAMP,
    last_seen_at text
);


--
-- Name: learning_student_question_pool; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.learning_student_question_pool AS
 SELECT student_id,
    question_id,
    source,
    status,
    base_weight,
    added_at,
    last_seen_at
   FROM public.learning_student_question_pool;


--
-- Name: learning_study_plan_tasks; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learning_study_plan_tasks (
    id bigint NOT NULL,
    plan_id bigint NOT NULL,
    student_id bigint NOT NULL,
    scheduled_date text NOT NULL,
    title text NOT NULL,
    task_type text DEFAULT 'remedial'::text NOT NULL,
    practice_book_id bigint,
    target_questions bigint DEFAULT 0 NOT NULL,
    estimated_minutes bigint DEFAULT 0 NOT NULL,
    status text DEFAULT 'pending'::text NOT NULL,
    completed_questions bigint DEFAULT 0 NOT NULL,
    completed_at text,
    created_at text DEFAULT (CURRENT_TIMESTAMP)::text NOT NULL,
    updated_at text DEFAULT (CURRENT_TIMESTAMP)::text NOT NULL,
    teacher_plan_id integer,
    subject_id integer,
    subject_name text,
    source_strategy text,
    recommendation_reason text
);


--
-- Name: learning_study_plan_tasks; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.learning_study_plan_tasks AS
 SELECT id,
    plan_id,
    student_id,
    scheduled_date,
    title,
    task_type,
    practice_book_id,
    target_questions,
    estimated_minutes,
    status,
    completed_questions,
    completed_at,
    created_at,
    updated_at
   FROM public.learning_study_plan_tasks;


--
-- Name: learning_study_plans; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learning_study_plans (
    id bigint NOT NULL,
    student_id bigint NOT NULL,
    subject text DEFAULT '数学'::text NOT NULL,
    title text NOT NULL,
    start_date text NOT NULL,
    end_date text NOT NULL,
    source_type text DEFAULT 'remedial'::text NOT NULL,
    status text DEFAULT 'active'::text NOT NULL,
    created_at text DEFAULT (CURRENT_TIMESTAMP)::text NOT NULL,
    updated_at text DEFAULT (CURRENT_TIMESTAMP)::text NOT NULL,
    class_plan_id integer,
    created_by_teacher_id integer,
    period_type text DEFAULT 'week'::text NOT NULL
);


--
-- Name: learning_study_plans; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.learning_study_plans AS
 SELECT id,
    student_id,
    subject,
    title,
    start_date,
    end_date,
    source_type,
    status,
    created_at,
    updated_at
   FROM public.learning_study_plans;


--
-- Name: platform_admin_accounts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.platform_admin_accounts (
    id bigint NOT NULL,
    username text NOT NULL,
    name text NOT NULL,
    password_hash text NOT NULL,
    status text DEFAULT 'active'::text NOT NULL,
    last_login_at text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: platform_admin_accounts; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.platform_admin_accounts AS
 SELECT id,
    username,
    name,
    password_hash,
    status,
    last_login_at,
    created_at,
    updated_at
   FROM public.platform_admin_accounts;


--
-- Name: question_bank_album_topics; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.question_bank_album_topics (
    topic_id bigint NOT NULL,
    album_id text NOT NULL,
    resource_uid text,
    topic_title text NOT NULL,
    topic_order bigint DEFAULT 0 NOT NULL,
    description text,
    created_at text DEFAULT CURRENT_TIMESTAMP,
    updated_at text DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: question_bank_album_topics; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.question_bank_album_topics AS
 SELECT topic_id,
    album_id,
    resource_uid,
    topic_title,
    topic_order,
    description,
    created_at,
    updated_at
   FROM public.question_bank_album_topics;


--
-- Name: question_bank_exam_question_score_rules; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.question_bank_exam_question_score_rules (
    id bigint NOT NULL,
    province_code text NOT NULL,
    province_name text NOT NULL,
    subject_id bigint NOT NULL,
    subject_name text NOT NULL,
    exam_type text DEFAULT '高考'::text NOT NULL,
    paper_type text NOT NULL,
    year bigint NOT NULL,
    question_no bigint NOT NULL,
    question_type text NOT NULL,
    default_score double precision NOT NULL,
    section_name text,
    source text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: question_bank_exam_question_score_rules; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.question_bank_exam_question_score_rules AS
 SELECT id,
    province_code,
    province_name,
    subject_id,
    subject_name,
    exam_type,
    paper_type,
    year,
    question_no,
    question_type,
    default_score,
    section_name,
    source,
    created_at,
    updated_at
   FROM public.question_bank_exam_question_score_rules;


--
-- Name: question_bank_paper_questions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.question_bank_paper_questions (
    paper_id text NOT NULL,
    question_id bigint NOT NULL,
    question_order bigint,
    question_no text,
    section text,
    question_type text,
    score double precision,
    source_json_path text,
    created_at text DEFAULT CURRENT_TIMESTAMP,
    source_category text,
    source_ref_id text,
    source_label text,
    node_uid text,
    qid text
);


--
-- Name: question_bank_paper_questions; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.question_bank_paper_questions AS
 SELECT paper_id,
    question_id,
    question_order,
    question_no,
    section,
    question_type,
    score,
    source_json_path,
    created_at,
    source_category,
    source_ref_id,
    source_label,
    node_uid,
    qid
   FROM public.question_bank_paper_questions;


--
-- Name: question_bank_papers; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.question_bank_papers (
    paper_id text NOT NULL,
    paper_title text,
    subject_id bigint,
    subject_name text,
    source_url text,
    json_path text,
    captured_at text,
    created_at text DEFAULT CURRENT_TIMESTAMP,
    updated_at text DEFAULT CURRENT_TIMESTAMP,
    bank_scope text DEFAULT 'system'::text NOT NULL,
    source_category text,
    paper_kind text,
    source_label text,
    owner_school_id bigint,
    owner_teacher_id bigint,
    owner_student_id bigint,
    upload_id text,
    exam_id bigint,
    resource_uid text,
    node_uid text
);


--
-- Name: question_bank_papers; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.question_bank_papers AS
 SELECT paper_id,
    paper_title,
    subject_id,
    subject_name,
    source_url,
    json_path,
    captured_at,
    created_at,
    updated_at,
    bank_scope,
    source_category,
    paper_kind,
    source_label,
    owner_school_id,
    owner_teacher_id,
    owner_student_id,
    upload_id,
    exam_id,
    resource_uid,
    node_uid
   FROM public.question_bank_papers;


--
-- Name: question_bank_qid_sequences; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.question_bank_qid_sequences (
    name text NOT NULL,
    next_value bigint NOT NULL
);


--
-- Name: question_bank_qid_sequences; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.question_bank_qid_sequences AS
 SELECT name,
    next_value
   FROM public.question_bank_qid_sequences;


--
-- Name: question_bank_question_knowledge_points; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.question_bank_question_knowledge_points (
    question_id bigint NOT NULL,
    knowledge_point_id bigint NOT NULL,
    weight double precision DEFAULT 1.0,
    detail_order bigint,
    qid text
);


--
-- Name: question_bank_question_knowledge_points; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.question_bank_question_knowledge_points AS
 SELECT question_id,
    knowledge_point_id,
    weight,
    detail_order,
    qid
   FROM public.question_bank_question_knowledge_points;


--
-- Name: question_bank_questions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.question_bank_questions (
    id bigint NOT NULL,
    qid text NOT NULL,
    content_hash text,
    vector_uri text,
    vector_ref text,
    payload_uri text,
    status text DEFAULT 'active'::text NOT NULL,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    canonical_paper_id text,
    canonical_source_qid text
);


--
-- Name: question_bank_questions; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.question_bank_questions AS
 SELECT id,
    qid,
    content_hash,
    vector_uri,
    vector_ref,
    payload_uri,
    status,
    created_at,
    updated_at
   FROM public.question_bank_questions;


--
-- Name: question_bank_recycled_qids; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.question_bank_recycled_qids (
    qid text NOT NULL,
    status text DEFAULT 'available'::text NOT NULL,
    recycled_from_question_id bigint,
    source_case_id bigint,
    reason text,
    recycled_by_id bigint,
    recycled_by_name text,
    recycled_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    allocated_at text
);


--
-- Name: question_bank_recycled_qids; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.question_bank_recycled_qids AS
 SELECT qid,
    status,
    recycled_from_question_id,
    source_case_id,
    reason,
    recycled_by_id,
    recycled_by_name,
    recycled_at,
    allocated_at
   FROM public.question_bank_recycled_qids;


--
-- Name: question_bank_resource_copy_events; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.question_bank_resource_copy_events (
    copy_id bigint NOT NULL,
    source_node_uid text NOT NULL,
    target_node_uid text NOT NULL,
    copied_by_type text NOT NULL,
    copied_by_id bigint,
    target_owner_type text NOT NULL,
    target_owner_id bigint,
    copy_mode text DEFAULT 'reference'::text NOT NULL,
    copied_at text DEFAULT CURRENT_TIMESTAMP,
    identifier_key text,
    identifier_value text
);


--
-- Name: question_bank_resource_copy_events; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.question_bank_resource_copy_events AS
 SELECT copy_id,
    source_node_uid,
    target_node_uid,
    copied_by_type,
    copied_by_id,
    target_owner_type,
    target_owner_id,
    copy_mode,
    copied_at,
    identifier_key,
    identifier_value
   FROM public.question_bank_resource_copy_events;


--
-- Name: question_bank_resource_nodes; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.question_bank_resource_nodes (
    node_uid text NOT NULL,
    node_kind text NOT NULL,
    parent_node_uid text,
    title text NOT NULL,
    resource_table text,
    resource_id text,
    resource_uid text,
    source_node_uid text,
    source_resource_uid text,
    source_category text,
    source_ref_id text,
    source_label text,
    content_type text,
    paper_kind text,
    bank_scope text DEFAULT 'system'::text NOT NULL,
    owner_type text,
    owner_id bigint,
    sort_order bigint DEFAULT 0 NOT NULL,
    depth bigint DEFAULT 0 NOT NULL,
    copy_policy text DEFAULT 'reference'::text NOT NULL,
    visibility text DEFAULT 'private'::text NOT NULL,
    status text DEFAULT 'active'::text NOT NULL,
    created_at text,
    updated_at text
);


--
-- Name: question_bank_resource_nodes; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.question_bank_resource_nodes AS
 SELECT node_uid,
    node_kind,
    parent_node_uid,
    title,
    resource_table,
    resource_id,
    resource_uid,
    source_node_uid,
    source_resource_uid,
    source_category,
    source_ref_id,
    source_label,
    content_type,
    paper_kind,
    bank_scope,
    owner_type,
    owner_id,
    sort_order,
    depth,
    copy_policy,
    visibility,
    status,
    created_at,
    updated_at
   FROM public.question_bank_resource_nodes;


--
-- Name: question_bank_resource_nodes_legacy_unique; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.question_bank_resource_nodes_legacy_unique (
    node_uid text NOT NULL,
    node_kind text NOT NULL,
    parent_node_uid text,
    title text NOT NULL,
    resource_table text,
    resource_id text,
    resource_uid text,
    source_node_uid text,
    source_resource_uid text,
    source_category text,
    source_ref_id text,
    source_label text,
    content_type text,
    paper_kind text,
    bank_scope text DEFAULT 'system'::text NOT NULL,
    owner_type text,
    owner_id bigint,
    sort_order bigint DEFAULT 0 NOT NULL,
    depth bigint DEFAULT 0 NOT NULL,
    copy_policy text DEFAULT 'copy_allowed'::text NOT NULL,
    visibility text DEFAULT 'private'::text NOT NULL,
    status text DEFAULT 'active'::text NOT NULL,
    created_at text DEFAULT CURRENT_TIMESTAMP,
    updated_at text DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: question_bank_resource_nodes_legacy_unique; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.question_bank_resource_nodes_legacy_unique AS
 SELECT node_uid,
    node_kind,
    parent_node_uid,
    title,
    resource_table,
    resource_id,
    resource_uid,
    source_node_uid,
    source_resource_uid,
    source_category,
    source_ref_id,
    source_label,
    content_type,
    paper_kind,
    bank_scope,
    owner_type,
    owner_id,
    sort_order,
    depth,
    copy_policy,
    visibility,
    status,
    created_at,
    updated_at
   FROM public.question_bank_resource_nodes_legacy_unique;


--
-- Name: question_bank_resource_uids; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.question_bank_resource_uids (
    resource_uid text NOT NULL,
    resource_type text NOT NULL,
    resource_table text NOT NULL,
    resource_id text NOT NULL,
    resource_title text,
    source_category text,
    bank_scope text DEFAULT 'system'::text NOT NULL,
    owner_type text,
    owner_id bigint,
    parent_resource_uid text,
    copy_policy text DEFAULT 'copy_allowed'::text NOT NULL,
    visibility text DEFAULT 'private'::text NOT NULL,
    version bigint DEFAULT 1 NOT NULL,
    status text DEFAULT 'active'::text NOT NULL,
    created_at text DEFAULT CURRENT_TIMESTAMP,
    updated_at text DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: question_bank_resource_uids; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.question_bank_resource_uids AS
 SELECT resource_uid,
    resource_type,
    resource_table,
    resource_id,
    resource_title,
    source_category,
    bank_scope,
    owner_type,
    owner_id,
    parent_resource_uid,
    copy_policy,
    visibility,
    version,
    status,
    created_at,
    updated_at
   FROM public.question_bank_resource_uids;


--
-- Name: question_bank_schema_migrations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.question_bank_schema_migrations (
    migration_key text NOT NULL,
    status text DEFAULT 'completed'::text NOT NULL,
    detail text,
    completed_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: question_bank_schema_migrations; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.question_bank_schema_migrations AS
 SELECT migration_key,
    status,
    detail,
    completed_at
   FROM public.question_bank_schema_migrations;


--
-- Name: question_bank_source_chapter_practice; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.question_bank_source_chapter_practice (
    id bigint NOT NULL,
    subject_id bigint,
    grade_id bigint,
    textbook_id bigint,
    chapter_id bigint,
    section_id bigint,
    knowledge_point_id bigint,
    source_label text,
    created_at text DEFAULT CURRENT_TIMESTAMP,
    updated_at text DEFAULT CURRENT_TIMESTAMP,
    resource_uid text
);


--
-- Name: question_bank_source_chapter_practice; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.question_bank_source_chapter_practice AS
 SELECT id,
    subject_id,
    grade_id,
    textbook_id,
    chapter_id,
    section_id,
    knowledge_point_id,
    source_label,
    created_at,
    updated_at,
    resource_uid
   FROM public.question_bank_source_chapter_practice;


--
-- Name: question_bank_source_premium_albums; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.question_bank_source_premium_albums (
    album_id bigint NOT NULL,
    album_name text NOT NULL,
    provider text,
    subject_id bigint,
    grade_id bigint,
    visibility text DEFAULT 'system'::text NOT NULL,
    created_at text DEFAULT CURRENT_TIMESTAMP,
    updated_at text DEFAULT CURRENT_TIMESTAMP,
    resource_uid text
);


--
-- Name: question_bank_source_premium_albums; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.question_bank_source_premium_albums AS
 SELECT album_id,
    album_name,
    provider,
    subject_id,
    grade_id,
    visibility,
    created_at,
    updated_at,
    resource_uid
   FROM public.question_bank_source_premium_albums;


--
-- Name: question_bank_subject_question_no_score_rules; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.question_bank_subject_question_no_score_rules (
    id bigint NOT NULL,
    subject_id bigint NOT NULL,
    subject_name text NOT NULL,
    question_no bigint NOT NULL,
    question_type text NOT NULL,
    default_score double precision NOT NULL,
    split_mode text DEFAULT 'whole'::text,
    note text,
    created_at text DEFAULT CURRENT_TIMESTAMP,
    updated_at text DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: question_bank_subject_question_no_score_rules; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.question_bank_subject_question_no_score_rules AS
 SELECT id,
    subject_id,
    subject_name,
    question_no,
    question_type,
    default_score,
    split_mode,
    note,
    created_at,
    updated_at
   FROM public.question_bank_subject_question_no_score_rules;


--
-- Name: question_bank_subject_question_type_score_rules; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.question_bank_subject_question_type_score_rules (
    id bigint NOT NULL,
    subject_id bigint NOT NULL,
    subject_name text NOT NULL,
    question_type text NOT NULL,
    default_score double precision NOT NULL,
    split_mode text DEFAULT 'whole'::text,
    note text,
    created_at text DEFAULT CURRENT_TIMESTAMP,
    updated_at text DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: question_bank_subject_question_type_score_rules; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.question_bank_subject_question_type_score_rules AS
 SELECT id,
    subject_id,
    subject_name,
    question_type,
    default_score,
    split_mode,
    note,
    created_at,
    updated_at
   FROM public.question_bank_subject_question_type_score_rules;


--
-- Name: recitation_ai_capabilities; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.recitation_ai_capabilities (
    capability_code bigint NOT NULL,
    name text NOT NULL,
    is_enabled bigint DEFAULT 1 NOT NULL,
    provider text NOT NULL,
    model_version text,
    status text DEFAULT 'unavailable'::text NOT NULL,
    config_json text DEFAULT '{}'::text NOT NULL,
    health_json text DEFAULT '{}'::text NOT NULL,
    last_tested_at text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: recitation_ai_capabilities; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.recitation_ai_capabilities AS
 SELECT capability_code,
    name,
    is_enabled,
    provider,
    model_version,
    status,
    config_json,
    health_json,
    last_tested_at,
    created_at,
    updated_at
   FROM public.recitation_ai_capabilities;


--
-- Name: recitation_articles; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.recitation_articles (
    id bigint NOT NULL,
    subject_id bigint NOT NULL,
    grade_id bigint NOT NULL,
    textbook_id bigint,
    chapter_id bigint,
    section_id bigint,
    title text NOT NULL,
    author text,
    source text DEFAULT 'teacher_created'::text NOT NULL,
    content_json text DEFAULT '{}'::text NOT NULL,
    content_version bigint DEFAULT 1 NOT NULL,
    status text DEFAULT 'active'::text NOT NULL,
    created_by_teacher_id bigint,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    payload_uri text DEFAULT ''::text NOT NULL,
    content_hash text DEFAULT ''::text NOT NULL,
    segment_count bigint DEFAULT 0 NOT NULL
);


--
-- Name: recitation_articles; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.recitation_articles AS
 SELECT id,
    subject_id,
    grade_id,
    textbook_id,
    chapter_id,
    section_id,
    title,
    author,
    source,
    content_json,
    content_version,
    status,
    created_by_teacher_id,
    created_at,
    updated_at,
    payload_uri,
    content_hash,
    segment_count
   FROM public.recitation_articles;


--
-- Name: recitation_attempt_events; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.recitation_attempt_events (
    id bigint NOT NULL,
    attempt_id bigint NOT NULL,
    segment_id text,
    event_type text NOT NULL,
    actor_type text DEFAULT 'system'::text NOT NULL,
    actor_id bigint,
    payload_json text DEFAULT '{}'::text NOT NULL,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: recitation_attempt_events; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.recitation_attempt_events AS
 SELECT id,
    attempt_id,
    segment_id,
    event_type,
    actor_type,
    actor_id,
    payload_json,
    created_at
   FROM public.recitation_attempt_events;


--
-- Name: recitation_attempt_recordings; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.recitation_attempt_recordings (
    id bigint NOT NULL,
    attempt_ref text NOT NULL,
    task_ref text NOT NULL,
    teacher_id bigint NOT NULL,
    class_id bigint NOT NULL,
    student_id bigint NOT NULL,
    article_ref text NOT NULL,
    audio_uri text NOT NULL,
    duration_seconds double precision DEFAULT 0 NOT NULL,
    transcript text DEFAULT ''::text NOT NULL,
    confidence double precision DEFAULT 0 NOT NULL,
    model_version text NOT NULL,
    status text DEFAULT 'recorded'::text NOT NULL,
    recorded_at text NOT NULL,
    retention_until text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: recitation_attempt_recordings; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.recitation_attempt_recordings AS
 SELECT id,
    attempt_ref,
    task_ref,
    teacher_id,
    class_id,
    student_id,
    article_ref,
    audio_uri,
    duration_seconds,
    transcript,
    confidence,
    model_version,
    status,
    recorded_at,
    retention_until,
    created_at,
    updated_at
   FROM public.recitation_attempt_recordings;


--
-- Name: recitation_attempt_review_audits; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.recitation_attempt_review_audits (
    id bigint NOT NULL,
    attempt_ref text NOT NULL,
    task_ref text NOT NULL,
    teacher_id bigint NOT NULL,
    class_id bigint NOT NULL,
    student_id bigint NOT NULL,
    score double precision NOT NULL,
    final_status text NOT NULL,
    summary_json text DEFAULT '{}'::text NOT NULL,
    teacher_note text DEFAULT ''::text NOT NULL,
    confirmed_at text NOT NULL,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: recitation_attempt_review_audits; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.recitation_attempt_review_audits AS
 SELECT id,
    attempt_ref,
    task_ref,
    teacher_id,
    class_id,
    student_id,
    score,
    final_status,
    summary_json,
    teacher_note,
    confirmed_at,
    created_at,
    updated_at
   FROM public.recitation_attempt_review_audits;


--
-- Name: recitation_attempts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.recitation_attempts (
    id bigint NOT NULL,
    task_id bigint NOT NULL,
    student_id bigint NOT NULL,
    attempt_num bigint DEFAULT 1 NOT NULL,
    status text DEFAULT 'running'::text NOT NULL,
    current_stage text,
    current_segment_id text,
    identity_status text DEFAULT 'pending'::text NOT NULL,
    hint_count bigint DEFAULT 0 NOT NULL,
    score double precision,
    result_json text DEFAULT '{}'::text NOT NULL,
    review_json text DEFAULT '{}'::text NOT NULL,
    audio_manifest_json text DEFAULT '[]'::text NOT NULL,
    started_at text,
    finished_at text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: recitation_attempts; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.recitation_attempts AS
 SELECT id,
    task_id,
    student_id,
    attempt_num,
    status,
    current_stage,
    current_segment_id,
    identity_status,
    hint_count,
    score,
    result_json,
    review_json,
    audio_manifest_json,
    started_at,
    finished_at,
    created_at,
    updated_at
   FROM public.recitation_attempts;


--
-- Name: recitation_class_student_profiles; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.recitation_class_student_profiles (
    class_id bigint NOT NULL,
    student_id bigint NOT NULL,
    student_no text,
    group_name text,
    voice_status text DEFAULT 'missing'::text NOT NULL,
    voice_profile_json text DEFAULT '{}'::text NOT NULL,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    voice_profile_uri text DEFAULT ''::text NOT NULL,
    voice_model_version text DEFAULT ''::text NOT NULL,
    voice_quality_score double precision,
    voice_consent_at text,
    voice_enrolled_at text
);


--
-- Name: recitation_class_student_profiles; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.recitation_class_student_profiles AS
 SELECT class_id,
    student_id,
    student_no,
    group_name,
    voice_status,
    voice_profile_json,
    created_at,
    updated_at,
    voice_profile_uri,
    voice_model_version,
    voice_quality_score,
    voice_consent_at,
    voice_enrolled_at
   FROM public.recitation_class_student_profiles;


--
-- Name: recitation_segment_evaluations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.recitation_segment_evaluations (
    id bigint NOT NULL,
    attempt_ref text NOT NULL,
    task_ref text NOT NULL,
    teacher_id bigint NOT NULL,
    class_id bigint NOT NULL,
    student_id bigint NOT NULL,
    article_ref text NOT NULL,
    recording_id bigint,
    segment_id text NOT NULL,
    segment_order bigint NOT NULL,
    evaluation_num bigint DEFAULT 1 NOT NULL,
    is_current bigint DEFAULT 1 NOT NULL,
    expected_text text NOT NULL,
    recognized_text text DEFAULT ''::text NOT NULL,
    decision text NOT NULL,
    similarity double precision NOT NULL,
    confidence double precision NOT NULL,
    duration_seconds double precision DEFAULT 0 NOT NULL,
    audio_start_seconds double precision DEFAULT 0 NOT NULL,
    audio_end_seconds double precision DEFAULT 0 NOT NULL,
    issues_json text DEFAULT '[]'::text NOT NULL,
    suggested_hint text,
    hint_used bigint DEFAULT 0 NOT NULL,
    audio_uri text DEFAULT ''::text NOT NULL,
    model_version text NOT NULL,
    teacher_decision text,
    teacher_note text,
    reviewed_by_teacher_id bigint,
    evaluated_at text NOT NULL,
    reviewed_at text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: recitation_segment_evaluations; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.recitation_segment_evaluations AS
 SELECT id,
    attempt_ref,
    task_ref,
    teacher_id,
    class_id,
    student_id,
    article_ref,
    recording_id,
    segment_id,
    segment_order,
    evaluation_num,
    is_current,
    expected_text,
    recognized_text,
    decision,
    similarity,
    confidence,
    duration_seconds,
    audio_start_seconds,
    audio_end_seconds,
    issues_json,
    suggested_hint,
    hint_used,
    audio_uri,
    model_version,
    teacher_decision,
    teacher_note,
    reviewed_by_teacher_id,
    evaluated_at,
    reviewed_at,
    created_at,
    updated_at
   FROM public.recitation_segment_evaluations;


--
-- Name: recitation_task_students; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.recitation_task_students (
    task_id bigint NOT NULL,
    student_id bigint NOT NULL,
    order_num bigint DEFAULT 0 NOT NULL,
    status text DEFAULT 'queued'::text NOT NULL,
    excluded_reason text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: recitation_task_students; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.recitation_task_students AS
 SELECT task_id,
    student_id,
    order_num,
    status,
    excluded_reason,
    created_at,
    updated_at
   FROM public.recitation_task_students;


--
-- Name: recitation_tasks; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.recitation_tasks (
    id bigint NOT NULL,
    teacher_id bigint NOT NULL,
    class_id bigint NOT NULL,
    article_id bigint NOT NULL,
    name text NOT NULL,
    status text DEFAULT 'draft'::text NOT NULL,
    config_json text DEFAULT '{}'::text NOT NULL,
    article_snapshot_json text DEFAULT '{}'::text NOT NULL,
    scheduled_at text,
    published_at text,
    completed_at text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: recitation_tasks; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.recitation_tasks AS
 SELECT id,
    teacher_id,
    class_id,
    article_id,
    name,
    status,
    config_json,
    article_snapshot_json,
    scheduled_at,
    published_at,
    completed_at,
    created_at,
    updated_at
   FROM public.recitation_tasks;


--
-- Name: recitation_voice_verifications; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.recitation_voice_verifications (
    id bigint NOT NULL,
    attempt_ref text NOT NULL,
    teacher_id bigint NOT NULL,
    class_id bigint NOT NULL,
    student_id bigint NOT NULL,
    decision text NOT NULL,
    similarity double precision NOT NULL,
    pass_threshold double precision NOT NULL,
    review_threshold double precision NOT NULL,
    quality_json text DEFAULT '{}'::text NOT NULL,
    model_version text NOT NULL,
    manual_decision text,
    manual_note text,
    manual_teacher_id bigint,
    verified_at text NOT NULL,
    manual_confirmed_at text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: recitation_voice_verifications; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.recitation_voice_verifications AS
 SELECT id,
    attempt_ref,
    teacher_id,
    class_id,
    student_id,
    decision,
    similarity,
    pass_threshold,
    review_threshold,
    quality_json,
    model_version,
    manual_decision,
    manual_note,
    manual_teacher_id,
    verified_at,
    manual_confirmed_at,
    created_at,
    updated_at
   FROM public.recitation_voice_verifications;


--
-- Name: school_org_class_student_bind_keys; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.school_org_class_student_bind_keys (
    id bigint NOT NULL,
    class_id bigint NOT NULL,
    teacher_id bigint NOT NULL,
    bind_key text NOT NULL,
    is_active bigint DEFAULT 1 NOT NULL,
    expires_at text,
    created_at text,
    updated_at text
);


--
-- Name: school_org_class_student_bind_keys; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.school_org_class_student_bind_keys AS
 SELECT id,
    class_id,
    teacher_id,
    bind_key,
    is_active,
    expires_at,
    created_at,
    updated_at
   FROM public.school_org_class_student_bind_keys;


--
-- Name: school_org_class_teacher_bind_keys; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.school_org_class_teacher_bind_keys (
    id bigint NOT NULL,
    class_id bigint NOT NULL,
    created_by_teacher_id bigint NOT NULL,
    bind_key text NOT NULL,
    is_active bigint DEFAULT 1 NOT NULL,
    expires_at text,
    created_at text,
    updated_at text
);


--
-- Name: school_org_class_teacher_bind_keys; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.school_org_class_teacher_bind_keys AS
 SELECT id,
    class_id,
    created_by_teacher_id,
    bind_key,
    is_active,
    expires_at,
    created_at,
    updated_at
   FROM public.school_org_class_teacher_bind_keys;


--
-- Name: school_org_classes; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.school_org_classes (
    id bigint NOT NULL,
    name text NOT NULL,
    school_id bigint,
    grade_id bigint NOT NULL,
    subject_id bigint NOT NULL,
    class_size bigint,
    is_virtual bigint DEFAULT 0 NOT NULL,
    source_type text DEFAULT 'admin_import'::text NOT NULL,
    created_by_teacher_id bigint
);


--
-- Name: school_org_classes; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.school_org_classes AS
 SELECT id,
    name,
    school_id,
    grade_id,
    subject_id,
    class_size,
    is_virtual,
    source_type,
    created_by_teacher_id
   FROM public.school_org_classes;


--
-- Name: school_org_grades; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.school_org_grades (
    id bigint NOT NULL,
    name text NOT NULL,
    order_num bigint
);


--
-- Name: school_org_grades; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.school_org_grades AS
 SELECT id,
    name,
    order_num
   FROM public.school_org_grades;


--
-- Name: school_org_regions_cities; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.school_org_regions_cities (
    code text NOT NULL,
    name text NOT NULL,
    province_code text NOT NULL,
    short_name text
);


--
-- Name: school_org_regions_cities; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.school_org_regions_cities AS
 SELECT code,
    name,
    province_code,
    short_name
   FROM public.school_org_regions_cities;


--
-- Name: school_org_regions_counties; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.school_org_regions_counties (
    code text NOT NULL,
    name text NOT NULL,
    city_code text NOT NULL,
    short_name text
);


--
-- Name: school_org_regions_counties; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.school_org_regions_counties AS
 SELECT code,
    name,
    city_code,
    short_name
   FROM public.school_org_regions_counties;


--
-- Name: school_org_regions_provinces; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.school_org_regions_provinces (
    code text NOT NULL,
    name text NOT NULL,
    short_name text
);


--
-- Name: school_org_regions_provinces; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.school_org_regions_provinces AS
 SELECT code,
    name,
    short_name
   FROM public.school_org_regions_provinces;


--
-- Name: school_org_schools; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.school_org_schools (
    id bigint NOT NULL,
    name text NOT NULL,
    province_code text NOT NULL,
    city_code text NOT NULL,
    county_code text NOT NULL,
    address text,
    lat double precision,
    lng double precision,
    created_at text DEFAULT CURRENT_TIMESTAMP,
    updated_at text DEFAULT CURRENT_TIMESTAMP,
    is_virtual bigint DEFAULT 0 NOT NULL,
    source_type text DEFAULT 'admin_import'::text NOT NULL,
    created_by_teacher_id bigint,
    verified_at text,
    bind_key text
);


--
-- Name: school_org_schools; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.school_org_schools AS
 SELECT id,
    name,
    province_code,
    city_code,
    county_code,
    address,
    lat,
    lng,
    created_at,
    updated_at,
    is_virtual,
    source_type,
    created_by_teacher_id,
    verified_at,
    bind_key
   FROM public.school_org_schools;


--
-- Name: student_bind_keys; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.student_bind_keys (
    id bigint NOT NULL,
    bind_key text NOT NULL,
    student_id bigint NOT NULL,
    is_active bigint DEFAULT 1 NOT NULL,
    used_by_account_id bigint,
    used_at text,
    expires_at text,
    key_format text DEFAULT 'XM-XXXX-XXXX-XXXX-XXXX'::text,
    generated_by text DEFAULT 'backend.secrets'::text,
    generation_note text,
    rotated_at text,
    created_at text,
    updated_at text
);


--
-- Name: student_bind_keys; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.student_bind_keys AS
 SELECT id,
    bind_key,
    student_id,
    is_active,
    used_by_account_id,
    used_at,
    expires_at,
    key_format,
    generated_by,
    generation_note,
    rotated_at,
    created_at,
    updated_at
   FROM public.student_bind_keys;


--
-- Name: student_class_bindings; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.student_class_bindings (
    id bigint NOT NULL,
    student_id bigint NOT NULL,
    class_id bigint NOT NULL,
    bind_key_id bigint,
    bound_by_account_id bigint,
    status text DEFAULT 'active'::text NOT NULL,
    created_at text,
    updated_at text
);


--
-- Name: student_class_bindings; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.student_class_bindings AS
 SELECT id,
    student_id,
    class_id,
    bind_key_id,
    bound_by_account_id,
    status,
    created_at,
    updated_at
   FROM public.student_class_bindings;


--
-- Name: student_profiles; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.student_profiles (
    id bigint NOT NULL,
    name text NOT NULL,
    class_id bigint NOT NULL,
    base_level bigint DEFAULT 3,
    learning_style text,
    password_hash text,
    is_virtual bigint DEFAULT 0 NOT NULL,
    source_type text DEFAULT 'admin_import'::text NOT NULL,
    created_by_teacher_id bigint
);


--
-- Name: student_profiles; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.student_profiles AS
 SELECT id,
    name,
    class_id,
    base_level,
    learning_style,
    password_hash,
    is_virtual,
    source_type,
    created_by_teacher_id
   FROM public.student_profiles;


--
-- Name: teacher_class_roles; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.teacher_class_roles (
    id bigint NOT NULL,
    teacher_id bigint NOT NULL,
    class_id bigint NOT NULL,
    role text DEFAULT 'owner'::text NOT NULL,
    created_at text
);


--
-- Name: teacher_class_roles; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.teacher_class_roles AS
 SELECT id,
    teacher_id,
    class_id,
    role,
    created_at
   FROM public.teacher_class_roles;


--
-- Name: teacher_profiles; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.teacher_profiles (
    id bigint NOT NULL,
    teacher_code text NOT NULL,
    name text NOT NULL,
    school_id bigint NOT NULL,
    subject_id bigint NOT NULL,
    password_hash text,
    created_at text,
    updated_at text
);


--
-- Name: teacher_profiles; Type: VIEW; Schema: formal; Owner: -
--

CREATE VIEW formal.teacher_profiles AS
 SELECT id,
    teacher_code,
    name,
    school_id,
    subject_id,
    password_hash,
    created_at,
    updated_at
   FROM public.teacher_profiles;


--
-- Name: ai_teacher_task_books_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.ai_teacher_task_books ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.ai_teacher_task_books_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: ai_teacher_tasks_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.ai_teacher_tasks ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.ai_teacher_tasks_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: analytics_demo_student_sessions_demo_student_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.analytics_demo_student_sessions ALTER COLUMN demo_student_id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.analytics_demo_student_sessions_demo_student_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: analytics_mastery_cache_meta; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.analytics_mastery_cache_meta (
    cache_key text NOT NULL,
    cache_value text NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: analytics_student_knowledge_question_occurrences; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.analytics_student_knowledge_question_occurrences (
    student_id bigint NOT NULL,
    knowledge_point_id bigint NOT NULL,
    question_id text NOT NULL,
    source_type text NOT NULL,
    source_id text NOT NULL,
    sub_weight real DEFAULT 1.0 NOT NULL,
    score real,
    source text,
    assigned_at text DEFAULT CURRENT_TIMESTAMP,
    last_updated text DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: analytics_student_rank_snapshots_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.analytics_student_rank_snapshots ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.analytics_student_rank_snapshots_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: curriculum_knowledge_points_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.curriculum_knowledge_points ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.curriculum_knowledge_points_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: curriculum_subjects_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.curriculum_subjects ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.curriculum_subjects_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: curriculum_textbook_chapters_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.curriculum_textbook_chapters ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.curriculum_textbook_chapters_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: curriculum_textbook_sections_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.curriculum_textbook_sections ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.curriculum_textbook_sections_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: curriculum_textbooks_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.curriculum_textbooks ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.curriculum_textbooks_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: identity_accounts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.identity_accounts ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.identity_accounts_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: identity_naming_conventions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.identity_naming_conventions ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.identity_naming_conventions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: identity_wechat_accounts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.identity_wechat_accounts ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.identity_wechat_accounts_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_attempt_item_key_migration_backup; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learning_attempt_item_key_migration_backup (
    migration_key text NOT NULL,
    attempt_id integer NOT NULL,
    student_id integer NOT NULL,
    paper_id text NOT NULL,
    old_question_id text NOT NULL,
    new_question_id text NOT NULL,
    sub_question text DEFAULT ''::text NOT NULL,
    judgement_state text NOT NULL,
    created_at text,
    backed_up_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: learning_class_study_plans; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learning_class_study_plans (
    id bigint NOT NULL,
    teacher_id integer NOT NULL,
    class_id integer NOT NULL,
    subject_id integer NOT NULL,
    subject_ids_json text DEFAULT '[]'::text NOT NULL,
    title text NOT NULL,
    period_type text NOT NULL,
    start_date text NOT NULL,
    end_date text NOT NULL,
    goal text DEFAULT '综合规划'::text NOT NULL,
    daily_minutes integer DEFAULT 30 NOT NULL,
    status text DEFAULT 'published'::text NOT NULL,
    student_ids_json text DEFAULT '[]'::text NOT NULL,
    config_json text DEFAULT '{}'::text NOT NULL,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: learning_class_study_plans_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.learning_class_study_plans_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: learning_class_study_plans_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.learning_class_study_plans_id_seq OWNED BY public.learning_class_study_plans.id;


--
-- Name: learning_exam_questions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.learning_exam_questions ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.learning_exam_questions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_exam_types_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.learning_exam_types ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.learning_exam_types_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_exams_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.learning_exams ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.learning_exams_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_historical_judgement_backfill_backup; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learning_historical_judgement_backfill_backup (
    migration_key text NOT NULL,
    attempt_id integer NOT NULL,
    student_id integer NOT NULL,
    paper_id text NOT NULL,
    item_key text NOT NULL,
    question_id text NOT NULL,
    sub_question text DEFAULT ''::text NOT NULL,
    judgement_state text NOT NULL,
    derivation text NOT NULL,
    created_at text,
    backed_up_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: learning_material_id_migration_backup; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learning_material_id_migration_backup (
    migration_key text NOT NULL,
    table_name text NOT NULL,
    row_id integer NOT NULL,
    old_paper_id text NOT NULL,
    new_paper_id text NOT NULL,
    backed_up_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: learning_mistake_book_items_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.learning_mistake_book_items ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.learning_mistake_book_items_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_mistake_books_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.learning_mistake_books ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.learning_mistake_books_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_paper_generation_jobs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learning_paper_generation_jobs (
    id bigint NOT NULL,
    strategy text NOT NULL,
    status text DEFAULT 'queued'::text NOT NULL,
    student_id integer,
    subject_id integer,
    source_type text DEFAULT 'api'::text NOT NULL,
    source_id text,
    request_json text DEFAULT '{}'::text NOT NULL,
    result_json text DEFAULT '{}'::text NOT NULL,
    error_text text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    started_at text,
    completed_at text,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: learning_paper_generation_jobs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.learning_paper_generation_jobs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: learning_paper_generation_jobs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.learning_paper_generation_jobs_id_seq OWNED BY public.learning_paper_generation_jobs.id;


--
-- Name: learning_paper_knowledge_selections; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learning_paper_knowledge_selections (
    id bigint NOT NULL,
    job_id integer,
    strategy text NOT NULL,
    student_id integer NOT NULL,
    subject_id integer NOT NULL,
    knowledge_point_id bigint NOT NULL,
    selection_batch_id text NOT NULL,
    source_task_id integer,
    source_book_id integer,
    selected_at text NOT NULL,
    cooldown_days integer DEFAULT 0 NOT NULL,
    next_eligible_at text NOT NULL,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: learning_paper_knowledge_selections_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.learning_paper_knowledge_selections_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: learning_paper_knowledge_selections_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.learning_paper_knowledge_selections_id_seq OWNED BY public.learning_paper_knowledge_selections.id;


--
-- Name: learning_practice_book_items_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.learning_practice_book_items ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.learning_practice_book_items_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_practice_books_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.learning_practice_books ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.learning_practice_books_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_practice_sessions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.learning_practice_sessions ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.learning_practice_sessions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_student_exam_question_results_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.learning_student_exam_question_results ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.learning_student_exam_question_results_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_student_exam_records_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.learning_student_exam_records ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.learning_student_exam_records_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_student_material_completion; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learning_student_material_completion (
    student_id integer NOT NULL,
    paper_id text NOT NULL,
    current_item_count integer DEFAULT 0 NOT NULL,
    judged_item_count integer DEFAULT 0 NOT NULL,
    is_complete integer DEFAULT 0 NOT NULL,
    updated_at text NOT NULL,
    CONSTRAINT learning_student_material_completion_current_item_count_check CHECK ((current_item_count >= 0)),
    CONSTRAINT learning_student_material_completion_is_complete_check CHECK ((is_complete = ANY (ARRAY[0, 1]))),
    CONSTRAINT learning_student_material_completion_judged_item_count_check CHECK ((judged_item_count >= 0))
);


--
-- Name: learning_student_paper_mistake_items_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.learning_student_paper_mistake_items ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.learning_student_paper_mistake_items_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_student_paper_practice_records_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.learning_student_paper_practice_records ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.learning_student_paper_practice_records_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_student_question_attempts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.learning_student_question_attempts ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.learning_student_question_attempts_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_study_plan_tasks_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.learning_study_plan_tasks ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.learning_study_plan_tasks_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_study_plans_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.learning_study_plans ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.learning_study_plans_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: platform_admin_accounts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.platform_admin_accounts ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.platform_admin_accounts_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: question_bank_cache_versions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.question_bank_cache_versions (
    cache_name text NOT NULL,
    version integer DEFAULT 1 NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: question_bank_exam_question_score_rules_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.question_bank_exam_question_score_rules ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.question_bank_exam_question_score_rules_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: question_bank_questions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.question_bank_questions ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.question_bank_questions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: question_bank_resource_assignment_migrations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.question_bank_resource_assignment_migrations (
    migration_key text NOT NULL,
    applied_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: question_bank_resource_assignments; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.question_bank_resource_assignments (
    id bigint NOT NULL,
    source_node_uid text NOT NULL,
    assigned_by_teacher_id integer NOT NULL,
    target_type text NOT NULL,
    target_id integer NOT NULL,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT question_bank_resource_assignments_target_type_check CHECK ((target_type = ANY (ARRAY['class'::text, 'student'::text])))
);


--
-- Name: question_bank_resource_assignments_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.question_bank_resource_assignments_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: question_bank_resource_assignments_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.question_bank_resource_assignments_id_seq OWNED BY public.question_bank_resource_assignments.id;


--
-- Name: question_bank_resource_copy_events_copy_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.question_bank_resource_copy_events ALTER COLUMN copy_id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.question_bank_resource_copy_events_copy_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: question_bank_source_chapter_practice_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.question_bank_source_chapter_practice ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.question_bank_source_chapter_practice_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: question_bank_subject_question_no_score_rules_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.question_bank_subject_question_no_score_rules ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.question_bank_subject_question_no_score_rules_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: question_bank_subject_question_type_score_rules_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.question_bank_subject_question_type_score_rules ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.question_bank_subject_question_type_score_rules_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: recitation_articles_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.recitation_articles ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.recitation_articles_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: recitation_attempt_events_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.recitation_attempt_events ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.recitation_attempt_events_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: recitation_attempt_recordings_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.recitation_attempt_recordings ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.recitation_attempt_recordings_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: recitation_attempt_review_audits_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.recitation_attempt_review_audits ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.recitation_attempt_review_audits_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: recitation_attempts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.recitation_attempts ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.recitation_attempts_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: recitation_segment_evaluations_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.recitation_segment_evaluations ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.recitation_segment_evaluations_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: recitation_tasks_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.recitation_tasks ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.recitation_tasks_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: recitation_voice_verifications_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.recitation_voice_verifications ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.recitation_voice_verifications_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: repair_duplicate_submission_attempts_20260827; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.repair_duplicate_submission_attempts_20260827 (
    id bigint,
    student_id bigint,
    paper_id text,
    question_id text,
    sub_question text,
    attempt_no bigint,
    is_correct bigint,
    created_at text,
    answer text,
    source text,
    mistake_book_id bigint,
    submit_batch_id text,
    scene_type text,
    repair_reason text,
    backed_up_at text
);


--
-- Name: repair_duplicate_submission_practice_20260827; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.repair_duplicate_submission_practice_20260827 (
    id bigint,
    student_id bigint,
    paper_id text,
    paper_title text,
    subject text,
    practice_count bigint,
    last_practiced_at text,
    created_at text,
    updated_at text,
    repair_reason text,
    backed_up_at text
);


--
-- Name: repair_qa_book_mistake_items_20260827; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.repair_qa_book_mistake_items_20260827 (
    id bigint,
    mistake_id bigint,
    qid text,
    parent_qid text,
    item_key text,
    label text,
    question_no text,
    paper_id text,
    paper_question_no text,
    item_type text,
    question_id bigint,
    created_at text
);


--
-- Name: repair_qa_generated_mistake_items_20260827; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.repair_qa_generated_mistake_items_20260827 (
    id bigint,
    student_id bigint,
    paper_id text,
    paper_title text,
    subject text,
    mistake_book_id bigint,
    question_qid text,
    question_id bigint,
    parent_qid text,
    item_key text,
    item_label text,
    question_no text,
    item_type text,
    created_at text,
    updated_at text
);


--
-- Name: repair_same_material_attempts_20260827; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.repair_same_material_attempts_20260827 (
    id bigint,
    student_id bigint,
    paper_id text,
    question_id text,
    sub_question text,
    attempt_no bigint,
    is_correct bigint,
    created_at text,
    answer text,
    source text,
    mistake_book_id bigint,
    submit_batch_id text,
    scene_type text,
    repair_reason text,
    backed_up_at text
);


--
-- Name: repair_same_material_practice_20260827; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.repair_same_material_practice_20260827 (
    id bigint,
    student_id bigint,
    paper_id text,
    paper_title text,
    subject text,
    practice_count bigint,
    last_practiced_at text,
    created_at text,
    updated_at text,
    repair_reason text,
    backed_up_at text
);


--
-- Name: school_org_class_student_bind_keys_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.school_org_class_student_bind_keys ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.school_org_class_student_bind_keys_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: school_org_class_teacher_bind_keys_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.school_org_class_teacher_bind_keys ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.school_org_class_teacher_bind_keys_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: school_org_classes_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.school_org_classes ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.school_org_classes_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: school_org_grades_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.school_org_grades ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.school_org_grades_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: school_org_schools_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.school_org_schools ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.school_org_schools_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: student_bind_keys_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.student_bind_keys ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.student_bind_keys_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: student_class_bindings_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.student_class_bindings ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.student_class_bindings_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: student_profiles_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.student_profiles ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.student_profiles_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: teacher_class_roles_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.teacher_class_roles ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.teacher_class_roles_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: teacher_profiles_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.teacher_profiles ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.teacher_profiles_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: question_bank_formal_revision_flags; Type: TABLE; Schema: review; Owner: -
--

CREATE TABLE review.question_bank_formal_revision_flags (
    qid text NOT NULL,
    marked_by_id bigint,
    marked_by_name text,
    marked_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: question_bank_hash_review_cases; Type: TABLE; Schema: review; Owner: -
--

CREATE TABLE review.question_bank_hash_review_cases (
    id bigint NOT NULL,
    source_qid text NOT NULL,
    candidate_qid text NOT NULL,
    content_hash text,
    status text DEFAULT 'pending'::text NOT NULL,
    case_origin text DEFAULT 'fast_import'::text NOT NULL,
    first_upload_id text,
    first_tmp_qid text,
    result_qid text,
    review_note text,
    reviewed_by_id bigint,
    reviewed_by_name text,
    reviewed_at text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: question_bank_hash_review_cases_id_seq; Type: SEQUENCE; Schema: review; Owner: -
--

ALTER TABLE review.question_bank_hash_review_cases ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME review.question_bank_hash_review_cases_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: question_bank_hash_review_reopen_events; Type: TABLE; Schema: review; Owner: -
--

CREATE TABLE review.question_bank_hash_review_reopen_events (
    id bigint NOT NULL,
    recycled_qid text NOT NULL,
    target_qid text NOT NULL,
    creator_case_id bigint NOT NULL,
    reopened_case_ids_json text NOT NULL,
    source_qids_json text NOT NULL,
    reason text,
    reopened_by_id bigint,
    reopened_by_name text,
    reopened_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: question_bank_hash_review_reopen_events_id_seq; Type: SEQUENCE; Schema: review; Owner: -
--

ALTER TABLE review.question_bank_hash_review_reopen_events ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME review.question_bank_hash_review_reopen_events_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: question_bank_processing_jobs; Type: TABLE; Schema: review; Owner: -
--

CREATE TABLE review.question_bank_processing_jobs (
    job_id text NOT NULL,
    upload_id text NOT NULL,
    processor text DEFAULT 'codex_cli'::text NOT NULL,
    status text DEFAULT 'queued'::text NOT NULL,
    workspace_path text NOT NULL,
    input_path text NOT NULL,
    output_path text NOT NULL,
    prompt_path text,
    log_path text,
    result_path text,
    requested_by_id bigint,
    requested_by_name text,
    requested_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    started_at text,
    finished_at text,
    pid bigint,
    exit_code bigint,
    error text,
    output_manifest_json text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    selected_files_json text
);


--
-- Name: question_bank_question_sources; Type: TABLE; Schema: review; Owner: -
--

CREATE TABLE review.question_bank_question_sources (
    id bigint NOT NULL,
    qid text NOT NULL,
    upload_id text NOT NULL,
    tmp_qid text NOT NULL,
    source_filename text,
    source_mime text,
    source_path text,
    source_page bigint,
    source_block_id text,
    owner_type text,
    owner_id text,
    bank_scope text,
    created_by_id bigint,
    created_by_name text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    source_qid text
);


--
-- Name: question_bank_question_sources_id_seq; Type: SEQUENCE; Schema: review; Owner: -
--

ALTER TABLE review.question_bank_question_sources ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME review.question_bank_question_sources_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: question_bank_review_migrations; Type: TABLE; Schema: review; Owner: -
--

CREATE TABLE review.question_bank_review_migrations (
    migration_key text NOT NULL,
    status text DEFAULT 'completed'::text NOT NULL,
    detail text,
    completed_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: question_bank_source_ai_generated; Type: TABLE; Schema: review; Owner: -
--

CREATE TABLE review.question_bank_source_ai_generated (
    generation_id bigint NOT NULL,
    creator_type text NOT NULL,
    creator_id bigint,
    bank_scope text DEFAULT 'teacher'::text NOT NULL,
    content_type text NOT NULL,
    paper_kind text,
    prompt text,
    model text,
    source_label text,
    created_at text DEFAULT CURRENT_TIMESTAMP,
    updated_at text DEFAULT CURRENT_TIMESTAMP,
    resource_uid text
);


--
-- Name: question_bank_source_qid_mappings; Type: TABLE; Schema: review; Owner: -
--

CREATE TABLE review.question_bank_source_qid_mappings (
    source_qid text NOT NULL,
    qid text NOT NULL,
    first_upload_id text,
    first_tmp_qid text,
    created_by_id bigint,
    created_by_name text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: question_bank_source_user_uploads; Type: TABLE; Schema: review; Owner: -
--

CREATE TABLE review.question_bank_source_user_uploads (
    upload_id bigint NOT NULL,
    uploader_type text NOT NULL,
    uploader_id bigint NOT NULL,
    bank_scope text NOT NULL,
    content_type text NOT NULL,
    paper_kind text,
    title text NOT NULL,
    file_name text,
    file_path text,
    parse_status text DEFAULT 'pending'::text NOT NULL,
    created_at text DEFAULT CURRENT_TIMESTAMP,
    updated_at text DEFAULT CURRENT_TIMESTAMP,
    resource_uid text
);


--
-- Name: question_bank_tmp_qid_recycle_bin; Type: TABLE; Schema: review; Owner: -
--

CREATE TABLE review.question_bank_tmp_qid_recycle_bin (
    tmp_qid bigint NOT NULL,
    recycled_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: question_bank_tmp_qid_sequences; Type: TABLE; Schema: review; Owner: -
--

CREATE TABLE review.question_bank_tmp_qid_sequences (
    name text NOT NULL,
    next_value bigint NOT NULL
);


--
-- Name: question_bank_upload_batches; Type: TABLE; Schema: review; Owner: -
--

CREATE TABLE review.question_bank_upload_batches (
    upload_id text NOT NULL,
    owner_type text NOT NULL,
    owner_id text,
    bank_scope text,
    source_filename text,
    source_mime text,
    source_path text,
    status text DEFAULT 'processing'::text NOT NULL,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    reviewed_by_id bigint,
    reviewed_by_name text,
    reviewed_at text,
    content_type text,
    paper_kind text,
    paper_id text,
    paper_title text,
    subject_id bigint,
    subject_name text,
    source_url text,
    source_category text,
    expected_item_count bigint,
    cache_path text,
    formal_path text,
    cache_deleted_at text,
    cache_cleanup_error text,
    processing_status text,
    processing_output_path text,
    processing_job_id text
);


--
-- Name: question_bank_upload_staging_items; Type: TABLE; Schema: review; Owner: -
--

CREATE TABLE review.question_bank_upload_staging_items (
    id bigint NOT NULL,
    upload_id text NOT NULL,
    tmp_qid text NOT NULL,
    item_order bigint,
    content_hash text,
    normalized_text text,
    payload_json text,
    status text DEFAULT 'parsed'::text NOT NULL,
    matched_qid text,
    formal_qid text,
    review_note text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    review_action text,
    reviewed_by_id bigint,
    reviewed_by_name text,
    reviewed_at text,
    source_qid text,
    similarity_query_hash text,
    similarity_candidates_json text,
    similarity_checked_at text,
    similarity_decision text
);


--
-- Name: question_bank_upload_staging_items_id_seq; Type: SEQUENCE; Schema: review; Owner: -
--

ALTER TABLE review.question_bank_upload_staging_items ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME review.question_bank_upload_staging_items_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: question_bank_user_upload_items; Type: TABLE; Schema: review; Owner: -
--

CREATE TABLE review.question_bank_user_upload_items (
    item_id bigint NOT NULL,
    upload_id text NOT NULL,
    item_order bigint DEFAULT 0 NOT NULL,
    content_type text NOT NULL,
    paper_kind text,
    raw_content text,
    parsed_content text,
    question_id bigint,
    paper_id text,
    album_id text,
    review_status text DEFAULT 'pending'::text NOT NULL,
    review_note text,
    created_at text DEFAULT CURRENT_TIMESTAMP,
    updated_at text DEFAULT CURRENT_TIMESTAMP,
    resource_uid text
);


--
-- Name: review_database_migrations; Type: TABLE; Schema: review; Owner: -
--

CREATE TABLE review.review_database_migrations (
    migration_key text NOT NULL,
    applied_at text NOT NULL,
    main_db_path text NOT NULL
);


--
-- Name: analytics_class_chapter_mastery; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.analytics_class_chapter_mastery (
    class_id bigint NOT NULL,
    chapter_id bigint NOT NULL,
    avg_mastery real,
    student_count integer DEFAULT 0 NOT NULL,
    last_updated text DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: analytics_class_section_mastery; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.analytics_class_section_mastery (
    class_id bigint NOT NULL,
    section_id bigint NOT NULL,
    avg_mastery real,
    student_count integer DEFAULT 0 NOT NULL,
    last_updated text DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: analytics_class_textbook_mastery; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.analytics_class_textbook_mastery (
    class_id bigint NOT NULL,
    book_id bigint NOT NULL,
    avg_mastery real,
    student_count integer DEFAULT 0 NOT NULL,
    last_updated text DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: analytics_demo_student_sessions; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.analytics_demo_student_sessions (
    demo_student_id bigint NOT NULL,
    template_student_id bigint NOT NULL,
    account_username text,
    session_key text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    last_used_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: analytics_demo_student_sessions_demo_student_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.analytics_demo_student_sessions ALTER COLUMN demo_student_id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.analytics_demo_student_sessions_demo_student_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: analytics_mastery_cache_meta; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.analytics_mastery_cache_meta (
    cache_key text NOT NULL,
    cache_value text NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: analytics_student_chapter_mastery; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.analytics_student_chapter_mastery (
    student_id bigint NOT NULL,
    chapter_id bigint NOT NULL,
    mastery_score double precision DEFAULT 0.0,
    last_updated text DEFAULT CURRENT_TIMESTAMP,
    practice_count integer DEFAULT 0 NOT NULL,
    weak_count integer DEFAULT 0 NOT NULL
);


--
-- Name: analytics_student_knowledge_mastery; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.analytics_student_knowledge_mastery (
    student_id bigint NOT NULL,
    knowledge_point_id bigint NOT NULL,
    mastery_score double precision DEFAULT 0.0,
    last_practiced text,
    practice_count bigint DEFAULT 0
);


--
-- Name: analytics_student_knowledge_question_results; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.analytics_student_knowledge_question_results (
    student_id bigint NOT NULL,
    knowledge_point_id bigint NOT NULL,
    question_id text NOT NULL,
    sub_weight double precision NOT NULL,
    score double precision,
    source text,
    assigned_at text DEFAULT CURRENT_TIMESTAMP,
    last_updated text DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: analytics_student_knowledge_question_summary; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.analytics_student_knowledge_question_summary (
    student_id bigint NOT NULL,
    knowledge_point_id bigint NOT NULL,
    eff_weight double precision DEFAULT 0.0,
    last_updated text DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: analytics_student_rank_snapshots; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.analytics_student_rank_snapshots (
    id bigint NOT NULL,
    snapshot_name text NOT NULL,
    student_id bigint NOT NULL,
    student_name text,
    class_id bigint NOT NULL,
    grade_id bigint NOT NULL,
    subject_id bigint,
    subject_name text,
    exam_id bigint,
    score double precision NOT NULL,
    class_rank bigint,
    grade_rank bigint,
    level text,
    class_size bigint,
    grade_size bigint,
    created_at text DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: analytics_student_rank_snapshots_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.analytics_student_rank_snapshots ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.analytics_student_rank_snapshots_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: analytics_student_section_mastery; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.analytics_student_section_mastery (
    student_id bigint NOT NULL,
    section_id bigint NOT NULL,
    mastery_score double precision DEFAULT 0.0,
    last_updated text DEFAULT CURRENT_TIMESTAMP,
    practice_count integer DEFAULT 0 NOT NULL,
    weak_count integer DEFAULT 0 NOT NULL
);


--
-- Name: analytics_student_textbook_mastery; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.analytics_student_textbook_mastery (
    student_id bigint NOT NULL,
    book_id bigint NOT NULL,
    mastery_score double precision DEFAULT 0.0,
    last_updated text DEFAULT CURRENT_TIMESTAMP,
    practice_count integer DEFAULT 0 NOT NULL,
    weak_count integer DEFAULT 0 NOT NULL
);


--
-- Name: identity_accounts; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.identity_accounts (
    id bigint NOT NULL,
    account_type text DEFAULT 'student'::text NOT NULL,
    account_key text NOT NULL,
    phone text,
    password_hash text NOT NULL,
    student_bind_key text,
    student_id bigint,
    teacher_id bigint,
    status text DEFAULT 'active'::text NOT NULL,
    created_at text,
    updated_at text,
    last_login_at text
);


--
-- Name: identity_accounts_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.identity_accounts ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.identity_accounts_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: identity_wechat_accounts; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.identity_wechat_accounts (
    id bigint NOT NULL,
    phone text,
    openid text,
    student_id bigint,
    created_at text,
    updated_at text,
    last_login_at text,
    last_phone_at text
);


--
-- Name: identity_wechat_accounts_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.identity_wechat_accounts ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.identity_wechat_accounts_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_data_migrations; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.learning_data_migrations (
    migration_key text NOT NULL,
    status text NOT NULL,
    affected_rows integer DEFAULT 0 NOT NULL,
    detail text,
    completed_at text DEFAULT to_char(CURRENT_TIMESTAMP, 'YYYY-MM-DD HH24:MI:SS'::text) NOT NULL
);


--
-- Name: learning_mistake_book_items; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.learning_mistake_book_items (
    id bigint NOT NULL,
    mistake_id bigint NOT NULL,
    qid text NOT NULL,
    parent_qid text,
    item_key text,
    label text,
    question_no text,
    paper_id text,
    paper_question_no text,
    item_type text,
    question_id bigint,
    created_at text
);


--
-- Name: learning_mistake_book_items_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.learning_mistake_book_items ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.learning_mistake_book_items_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_mistake_books; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.learning_mistake_books (
    id bigint NOT NULL,
    student_id bigint NOT NULL,
    category text,
    subject_text text,
    term_text text,
    name text NOT NULL,
    source text,
    status text,
    assigned_date text,
    created_at text DEFAULT CURRENT_TIMESTAMP,
    updated_at text DEFAULT CURRENT_TIMESTAMP,
    term_no bigint
);


--
-- Name: learning_mistake_books_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.learning_mistake_books ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.learning_mistake_books_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_paper_generation_jobs; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.learning_paper_generation_jobs (
    id bigint NOT NULL,
    strategy text NOT NULL,
    status text DEFAULT 'queued'::text NOT NULL,
    student_id integer,
    subject_id integer,
    source_type text DEFAULT 'api'::text NOT NULL,
    source_id text,
    request_json text DEFAULT '{}'::text NOT NULL,
    result_json text DEFAULT '{}'::text NOT NULL,
    error_text text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    started_at text,
    completed_at text,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: learning_paper_generation_jobs_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

CREATE SEQUENCE virtual.learning_paper_generation_jobs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: learning_paper_generation_jobs_id_seq; Type: SEQUENCE OWNED BY; Schema: virtual; Owner: -
--

ALTER SEQUENCE virtual.learning_paper_generation_jobs_id_seq OWNED BY virtual.learning_paper_generation_jobs.id;


--
-- Name: learning_paper_knowledge_selections; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.learning_paper_knowledge_selections (
    id bigint NOT NULL,
    job_id integer,
    strategy text NOT NULL,
    student_id integer NOT NULL,
    subject_id integer NOT NULL,
    knowledge_point_id bigint NOT NULL,
    selection_batch_id text NOT NULL,
    source_task_id integer,
    source_book_id integer,
    selected_at text NOT NULL,
    cooldown_days integer DEFAULT 0 NOT NULL,
    next_eligible_at text NOT NULL,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: learning_paper_knowledge_selections_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

CREATE SEQUENCE virtual.learning_paper_knowledge_selections_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: learning_paper_knowledge_selections_id_seq; Type: SEQUENCE OWNED BY; Schema: virtual; Owner: -
--

ALTER SEQUENCE virtual.learning_paper_knowledge_selections_id_seq OWNED BY virtual.learning_paper_knowledge_selections.id;


--
-- Name: learning_practice_book_items; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.learning_practice_book_items (
    id bigint NOT NULL,
    book_id bigint NOT NULL,
    ord bigint NOT NULL,
    qid text NOT NULL,
    qtype text DEFAULT ''::text,
    src text DEFAULT ''::text,
    paper_id text
);


--
-- Name: learning_practice_book_items_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.learning_practice_book_items ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.learning_practice_book_items_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_practice_books; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.learning_practice_books (
    id bigint NOT NULL,
    student_id bigint NOT NULL,
    category text NOT NULL,
    subject text NOT NULL,
    term text DEFAULT ''::text,
    name text NOT NULL,
    source text NOT NULL,
    status text DEFAULT '未复习'::text NOT NULL,
    created_at text DEFAULT CURRENT_TIMESTAMP,
    term_no bigint
);


--
-- Name: learning_practice_books_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.learning_practice_books ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.learning_practice_books_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_practice_sessions; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.learning_practice_sessions (
    id bigint NOT NULL,
    student_id bigint NOT NULL,
    subject text DEFAULT '数学'::text NOT NULL,
    source_type text NOT NULL,
    source_name text NOT NULL,
    practiced_at text NOT NULL,
    total_questions bigint DEFAULT 0 NOT NULL,
    correct_questions bigint DEFAULT 0 NOT NULL,
    wrong_questions bigint DEFAULT 0 NOT NULL,
    unanswered_questions bigint DEFAULT 0 NOT NULL,
    duration_seconds bigint DEFAULT 0 NOT NULL,
    entry_method text DEFAULT 'manual'::text NOT NULL,
    source_ref text,
    practice_book_id bigint,
    plan_task_id bigint,
    notes text,
    created_at text DEFAULT (CURRENT_TIMESTAMP)::text NOT NULL,
    updated_at text DEFAULT (CURRENT_TIMESTAMP)::text NOT NULL,
    content_key text
);


--
-- Name: learning_practice_sessions_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.learning_practice_sessions ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.learning_practice_sessions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_student_exam_question_results; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.learning_student_exam_question_results (
    id bigint NOT NULL,
    record_id bigint NOT NULL,
    exam_question_id bigint NOT NULL,
    student_answer text,
    score_obtained double precision NOT NULL,
    is_correct bigint NOT NULL,
    time_spent bigint
);


--
-- Name: learning_student_exam_question_results_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.learning_student_exam_question_results ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.learning_student_exam_question_results_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_student_exam_records; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.learning_student_exam_records (
    id bigint NOT NULL,
    student_id bigint NOT NULL,
    exam_id bigint NOT NULL,
    total_score double precision NOT NULL,
    start_time text,
    end_time text,
    is_completed bigint DEFAULT 0
);


--
-- Name: learning_student_exam_records_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.learning_student_exam_records ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.learning_student_exam_records_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_student_paper_mistake_items; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.learning_student_paper_mistake_items (
    id bigint NOT NULL,
    student_id bigint NOT NULL,
    paper_id text NOT NULL,
    paper_title text,
    subject text,
    mistake_book_id bigint,
    question_qid text NOT NULL,
    question_id bigint,
    parent_qid text,
    item_key text NOT NULL,
    item_label text,
    question_no text,
    item_type text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: learning_student_paper_mistake_items_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.learning_student_paper_mistake_items ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.learning_student_paper_mistake_items_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_student_paper_practice_records; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.learning_student_paper_practice_records (
    id bigint NOT NULL,
    student_id bigint NOT NULL,
    paper_id text NOT NULL,
    paper_title text,
    subject text,
    practice_count bigint DEFAULT 0 NOT NULL,
    last_practiced_at text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: learning_student_paper_practice_records_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.learning_student_paper_practice_records ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.learning_student_paper_practice_records_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_student_question_attempts; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.learning_student_question_attempts (
    student_id bigint,
    paper_id text,
    question_id text,
    sub_question text,
    attempt_no bigint,
    is_correct bigint,
    created_at text,
    answer text,
    source text DEFAULT 'real_paper'::text NOT NULL,
    mistake_book_id bigint,
    submit_batch_id text,
    scene_type text,
    judgement_state text,
    id bigint NOT NULL
);


--
-- Name: learning_student_question_attempts_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

CREATE SEQUENCE virtual.learning_student_question_attempts_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: learning_student_question_attempts_id_seq; Type: SEQUENCE OWNED BY; Schema: virtual; Owner: -
--

ALTER SEQUENCE virtual.learning_student_question_attempts_id_seq OWNED BY virtual.learning_student_question_attempts.id;


--
-- Name: learning_student_question_pool; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.learning_student_question_pool (
    student_id bigint NOT NULL,
    question_id bigint NOT NULL,
    source text DEFAULT 'manual'::text,
    status text DEFAULT 'active'::text,
    base_weight double precision,
    added_at text DEFAULT CURRENT_TIMESTAMP,
    last_seen_at text
);


--
-- Name: learning_study_plan_tasks; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.learning_study_plan_tasks (
    id bigint NOT NULL,
    plan_id bigint NOT NULL,
    student_id bigint NOT NULL,
    scheduled_date text NOT NULL,
    title text NOT NULL,
    task_type text DEFAULT 'remedial'::text NOT NULL,
    practice_book_id bigint,
    target_questions bigint DEFAULT 0 NOT NULL,
    estimated_minutes bigint DEFAULT 0 NOT NULL,
    status text DEFAULT 'pending'::text NOT NULL,
    completed_questions bigint DEFAULT 0 NOT NULL,
    completed_at text,
    created_at text DEFAULT (CURRENT_TIMESTAMP)::text NOT NULL,
    updated_at text DEFAULT (CURRENT_TIMESTAMP)::text NOT NULL
);


--
-- Name: learning_study_plan_tasks_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.learning_study_plan_tasks ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.learning_study_plan_tasks_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_study_plans; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.learning_study_plans (
    id bigint NOT NULL,
    student_id bigint NOT NULL,
    subject text DEFAULT '数学'::text NOT NULL,
    title text NOT NULL,
    start_date text NOT NULL,
    end_date text NOT NULL,
    source_type text DEFAULT 'remedial'::text NOT NULL,
    status text DEFAULT 'active'::text NOT NULL,
    created_at text DEFAULT (CURRENT_TIMESTAMP)::text NOT NULL,
    updated_at text DEFAULT (CURRENT_TIMESTAMP)::text NOT NULL
);


--
-- Name: learning_study_plans_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.learning_study_plans ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.learning_study_plans_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: question_bank_resource_copy_events; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.question_bank_resource_copy_events (
    copy_id bigint NOT NULL,
    source_node_uid text NOT NULL,
    target_node_uid text NOT NULL,
    copied_by_type text NOT NULL,
    copied_by_id bigint,
    target_owner_type text NOT NULL,
    target_owner_id bigint,
    copy_mode text DEFAULT 'reference'::text NOT NULL,
    copied_at text DEFAULT CURRENT_TIMESTAMP,
    identifier_key text,
    identifier_value text
);


--
-- Name: question_bank_resource_copy_events_copy_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.question_bank_resource_copy_events ALTER COLUMN copy_id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.question_bank_resource_copy_events_copy_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: question_bank_resource_nodes; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.question_bank_resource_nodes (
    node_uid text NOT NULL,
    node_kind text NOT NULL,
    parent_node_uid text,
    title text NOT NULL,
    resource_table text,
    resource_id text,
    resource_uid text,
    source_node_uid text,
    source_resource_uid text,
    source_category text,
    source_ref_id text,
    source_label text,
    content_type text,
    paper_kind text,
    bank_scope text DEFAULT 'system'::text NOT NULL,
    owner_type text,
    owner_id bigint,
    sort_order bigint DEFAULT 0 NOT NULL,
    depth bigint DEFAULT 0 NOT NULL,
    copy_policy text DEFAULT 'reference'::text NOT NULL,
    visibility text DEFAULT 'private'::text NOT NULL,
    status text DEFAULT 'active'::text NOT NULL,
    created_at text,
    updated_at text
);


--
-- Name: question_bank_resource_uids; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.question_bank_resource_uids (
    resource_uid bigint NOT NULL,
    resource_type text NOT NULL,
    resource_table text NOT NULL,
    resource_id text NOT NULL,
    resource_title text,
    source_category text,
    bank_scope text DEFAULT 'system'::text NOT NULL,
    owner_type text,
    owner_id bigint,
    parent_resource_uid text,
    copy_policy text DEFAULT 'copy_allowed'::text NOT NULL,
    visibility text DEFAULT 'private'::text NOT NULL,
    version bigint DEFAULT 1 NOT NULL,
    status text DEFAULT 'active'::text NOT NULL,
    created_at text DEFAULT CURRENT_TIMESTAMP,
    updated_at text DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: recitation_attempt_recordings; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.recitation_attempt_recordings (
    id bigint NOT NULL,
    attempt_ref text NOT NULL,
    task_ref text NOT NULL,
    teacher_id bigint NOT NULL,
    class_id bigint NOT NULL,
    student_id bigint NOT NULL,
    article_ref text NOT NULL,
    audio_uri text NOT NULL,
    duration_seconds double precision DEFAULT 0 NOT NULL,
    transcript text DEFAULT ''::text NOT NULL,
    confidence double precision DEFAULT 0 NOT NULL,
    model_version text NOT NULL,
    status text DEFAULT 'recorded'::text NOT NULL,
    recorded_at text NOT NULL,
    retention_until text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: recitation_attempt_recordings_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.recitation_attempt_recordings ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.recitation_attempt_recordings_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: recitation_attempt_review_audits; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.recitation_attempt_review_audits (
    id bigint NOT NULL,
    attempt_ref text NOT NULL,
    task_ref text NOT NULL,
    teacher_id bigint NOT NULL,
    class_id bigint NOT NULL,
    student_id bigint NOT NULL,
    score double precision NOT NULL,
    final_status text NOT NULL,
    summary_json text DEFAULT '{}'::text NOT NULL,
    teacher_note text DEFAULT ''::text NOT NULL,
    confirmed_at text NOT NULL,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: recitation_attempt_review_audits_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.recitation_attempt_review_audits ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.recitation_attempt_review_audits_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: recitation_attempts; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.recitation_attempts (
    id bigint NOT NULL,
    task_id bigint NOT NULL,
    student_id bigint NOT NULL,
    attempt_num bigint DEFAULT 1 NOT NULL,
    status text DEFAULT 'running'::text NOT NULL,
    current_stage text,
    current_segment_id text,
    identity_status text DEFAULT 'pending'::text NOT NULL,
    hint_count bigint DEFAULT 0 NOT NULL,
    score double precision,
    result_json text DEFAULT '{}'::text NOT NULL,
    review_json text DEFAULT '{}'::text NOT NULL,
    audio_manifest_json text DEFAULT '[]'::text NOT NULL,
    started_at text,
    finished_at text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: recitation_attempts_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.recitation_attempts ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.recitation_attempts_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: recitation_class_student_profiles; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.recitation_class_student_profiles (
    class_id bigint NOT NULL,
    student_id bigint NOT NULL,
    student_no text,
    group_name text,
    voice_status text DEFAULT 'missing'::text NOT NULL,
    voice_profile_json text DEFAULT '{}'::text NOT NULL,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    voice_profile_uri text DEFAULT ''::text NOT NULL,
    voice_model_version text DEFAULT ''::text NOT NULL,
    voice_quality_score double precision,
    voice_consent_at text,
    voice_enrolled_at text
);


--
-- Name: recitation_segment_evaluations; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.recitation_segment_evaluations (
    id bigint NOT NULL,
    attempt_ref text NOT NULL,
    task_ref text NOT NULL,
    teacher_id bigint NOT NULL,
    class_id bigint NOT NULL,
    student_id bigint NOT NULL,
    article_ref text NOT NULL,
    recording_id bigint,
    segment_id text NOT NULL,
    segment_order bigint NOT NULL,
    evaluation_num bigint DEFAULT 1 NOT NULL,
    is_current bigint DEFAULT 1 NOT NULL,
    expected_text text NOT NULL,
    recognized_text text DEFAULT ''::text NOT NULL,
    decision text NOT NULL,
    similarity double precision NOT NULL,
    confidence double precision NOT NULL,
    duration_seconds double precision DEFAULT 0 NOT NULL,
    audio_start_seconds double precision DEFAULT 0 NOT NULL,
    audio_end_seconds double precision DEFAULT 0 NOT NULL,
    issues_json text DEFAULT '[]'::text NOT NULL,
    suggested_hint text,
    hint_used bigint DEFAULT 0 NOT NULL,
    audio_uri text DEFAULT ''::text NOT NULL,
    model_version text NOT NULL,
    teacher_decision text,
    teacher_note text,
    reviewed_by_teacher_id bigint,
    evaluated_at text NOT NULL,
    reviewed_at text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: recitation_segment_evaluations_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.recitation_segment_evaluations ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.recitation_segment_evaluations_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: recitation_task_students; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.recitation_task_students (
    task_id bigint NOT NULL,
    student_id bigint NOT NULL,
    order_num bigint DEFAULT 0 NOT NULL,
    status text DEFAULT 'queued'::text NOT NULL,
    excluded_reason text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: recitation_voice_verifications; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.recitation_voice_verifications (
    id bigint NOT NULL,
    attempt_ref text NOT NULL,
    teacher_id bigint NOT NULL,
    class_id bigint NOT NULL,
    student_id bigint NOT NULL,
    decision text NOT NULL,
    similarity double precision NOT NULL,
    pass_threshold double precision NOT NULL,
    review_threshold double precision NOT NULL,
    quality_json text DEFAULT '{}'::text NOT NULL,
    model_version text NOT NULL,
    manual_decision text,
    manual_note text,
    manual_teacher_id bigint,
    verified_at text NOT NULL,
    manual_confirmed_at text,
    created_at text DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at text DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Name: recitation_voice_verifications_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.recitation_voice_verifications ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.recitation_voice_verifications_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: student_bind_keys; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.student_bind_keys (
    id bigint NOT NULL,
    bind_key text NOT NULL,
    student_id bigint NOT NULL,
    is_active bigint DEFAULT 1 NOT NULL,
    used_by_account_id bigint,
    used_at text,
    expires_at text,
    key_format text DEFAULT 'XM-XXXX-XXXX-XXXX-XXXX'::text,
    generated_by text DEFAULT 'backend.secrets'::text,
    generation_note text,
    rotated_at text,
    created_at text,
    updated_at text
);


--
-- Name: student_bind_keys_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.student_bind_keys ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.student_bind_keys_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: student_class_bindings; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.student_class_bindings (
    id bigint NOT NULL,
    student_id bigint NOT NULL,
    class_id bigint NOT NULL,
    bind_key_id bigint,
    bound_by_account_id bigint,
    status text DEFAULT 'active'::text NOT NULL,
    created_at text,
    updated_at text
);


--
-- Name: student_class_bindings_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.student_class_bindings ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.student_class_bindings_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: student_profiles; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.student_profiles (
    id bigint NOT NULL,
    name text NOT NULL,
    class_id bigint NOT NULL,
    base_level bigint DEFAULT 3,
    learning_style text,
    password_hash text,
    is_virtual bigint DEFAULT 0 NOT NULL,
    source_type text DEFAULT 'admin_import'::text NOT NULL,
    created_by_teacher_id bigint
);


--
-- Name: student_profiles_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.student_profiles ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.student_profiles_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: virtual_student_sync_metadata; Type: TABLE; Schema: virtual; Owner: -
--

CREATE TABLE virtual.virtual_student_sync_metadata (
    student_id bigint NOT NULL,
    source_db text NOT NULL,
    synced_at text NOT NULL,
    sync_date text NOT NULL
);


--
-- Name: virtual_student_sync_metadata_student_id_seq; Type: SEQUENCE; Schema: virtual; Owner: -
--

ALTER TABLE virtual.virtual_student_sync_metadata ALTER COLUMN student_id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME virtual.virtual_student_sync_metadata_student_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: learning_class_study_plans id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_class_study_plans ALTER COLUMN id SET DEFAULT nextval('public.learning_class_study_plans_id_seq'::regclass);


--
-- Name: learning_paper_generation_jobs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_paper_generation_jobs ALTER COLUMN id SET DEFAULT nextval('public.learning_paper_generation_jobs_id_seq'::regclass);


--
-- Name: learning_paper_knowledge_selections id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_paper_knowledge_selections ALTER COLUMN id SET DEFAULT nextval('public.learning_paper_knowledge_selections_id_seq'::regclass);


--
-- Name: question_bank_resource_assignments id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.question_bank_resource_assignments ALTER COLUMN id SET DEFAULT nextval('public.question_bank_resource_assignments_id_seq'::regclass);


--
-- Name: learning_paper_generation_jobs id; Type: DEFAULT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.learning_paper_generation_jobs ALTER COLUMN id SET DEFAULT nextval('virtual.learning_paper_generation_jobs_id_seq'::regclass);


--
-- Name: learning_paper_knowledge_selections id; Type: DEFAULT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.learning_paper_knowledge_selections ALTER COLUMN id SET DEFAULT nextval('virtual.learning_paper_knowledge_selections_id_seq'::regclass);


--
-- Name: learning_student_question_attempts id; Type: DEFAULT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.learning_student_question_attempts ALTER COLUMN id SET DEFAULT nextval('virtual.learning_student_question_attempts_id_seq'::regclass);


--
-- Name: ai_teacher_task_books ai_teacher_task_books_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_teacher_task_books
    ADD CONSTRAINT ai_teacher_task_books_pkey PRIMARY KEY (id);


--
-- Name: ai_teacher_tasks ai_teacher_tasks_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_teacher_tasks
    ADD CONSTRAINT ai_teacher_tasks_pkey PRIMARY KEY (id);


--
-- Name: analytics_class_chapter_mastery analytics_class_chapter_mastery_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.analytics_class_chapter_mastery
    ADD CONSTRAINT analytics_class_chapter_mastery_pkey PRIMARY KEY (class_id, chapter_id);


--
-- Name: analytics_class_knowledge_mastery analytics_class_knowledge_mastery_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.analytics_class_knowledge_mastery
    ADD CONSTRAINT analytics_class_knowledge_mastery_pkey PRIMARY KEY (class_id, knowledge_point_id);


--
-- Name: analytics_class_section_mastery analytics_class_section_mastery_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.analytics_class_section_mastery
    ADD CONSTRAINT analytics_class_section_mastery_pkey PRIMARY KEY (class_id, section_id);


--
-- Name: analytics_class_textbook_mastery analytics_class_textbook_mastery_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.analytics_class_textbook_mastery
    ADD CONSTRAINT analytics_class_textbook_mastery_pkey PRIMARY KEY (class_id, book_id);


--
-- Name: analytics_demo_student_sessions analytics_demo_student_sessions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.analytics_demo_student_sessions
    ADD CONSTRAINT analytics_demo_student_sessions_pkey PRIMARY KEY (demo_student_id);


--
-- Name: analytics_mastery_cache_meta analytics_mastery_cache_meta_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.analytics_mastery_cache_meta
    ADD CONSTRAINT analytics_mastery_cache_meta_pkey PRIMARY KEY (cache_key);


--
-- Name: analytics_student_chapter_mastery analytics_student_chapter_mastery_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.analytics_student_chapter_mastery
    ADD CONSTRAINT analytics_student_chapter_mastery_pkey PRIMARY KEY (student_id, chapter_id);


--
-- Name: analytics_student_knowledge_mastery analytics_student_knowledge_mastery_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.analytics_student_knowledge_mastery
    ADD CONSTRAINT analytics_student_knowledge_mastery_pkey PRIMARY KEY (student_id, knowledge_point_id);


--
-- Name: analytics_student_knowledge_question_occurrences analytics_student_knowledge_question_occurrences_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.analytics_student_knowledge_question_occurrences
    ADD CONSTRAINT analytics_student_knowledge_question_occurrences_pkey PRIMARY KEY (student_id, knowledge_point_id, question_id, source_type, source_id);


--
-- Name: analytics_student_knowledge_question_results analytics_student_knowledge_question_results_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.analytics_student_knowledge_question_results
    ADD CONSTRAINT analytics_student_knowledge_question_results_pkey PRIMARY KEY (student_id, knowledge_point_id, question_id);


--
-- Name: analytics_student_knowledge_question_summary analytics_student_knowledge_question_summary_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.analytics_student_knowledge_question_summary
    ADD CONSTRAINT analytics_student_knowledge_question_summary_pkey PRIMARY KEY (student_id, knowledge_point_id);


--
-- Name: analytics_student_rank_snapshots analytics_student_rank_snapshots_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.analytics_student_rank_snapshots
    ADD CONSTRAINT analytics_student_rank_snapshots_pkey PRIMARY KEY (id);


--
-- Name: analytics_student_section_mastery analytics_student_section_mastery_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.analytics_student_section_mastery
    ADD CONSTRAINT analytics_student_section_mastery_pkey PRIMARY KEY (student_id, section_id);


--
-- Name: analytics_student_textbook_mastery analytics_student_textbook_mastery_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.analytics_student_textbook_mastery
    ADD CONSTRAINT analytics_student_textbook_mastery_pkey PRIMARY KEY (student_id, book_id);


--
-- Name: curriculum_knowledge_points curriculum_knowledge_points_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.curriculum_knowledge_points
    ADD CONSTRAINT curriculum_knowledge_points_pkey PRIMARY KEY (id);


--
-- Name: curriculum_subjects curriculum_subjects_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.curriculum_subjects
    ADD CONSTRAINT curriculum_subjects_pkey PRIMARY KEY (id);


--
-- Name: curriculum_textbook_chapters curriculum_textbook_chapters_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.curriculum_textbook_chapters
    ADD CONSTRAINT curriculum_textbook_chapters_pkey PRIMARY KEY (id);


--
-- Name: curriculum_textbook_section_knowledge_points curriculum_textbook_section_knowledge_points_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.curriculum_textbook_section_knowledge_points
    ADD CONSTRAINT curriculum_textbook_section_knowledge_points_pkey PRIMARY KEY (section_id, knowledge_point_id);


--
-- Name: curriculum_textbook_sections curriculum_textbook_sections_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.curriculum_textbook_sections
    ADD CONSTRAINT curriculum_textbook_sections_pkey PRIMARY KEY (id);


--
-- Name: curriculum_textbooks curriculum_textbooks_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.curriculum_textbooks
    ADD CONSTRAINT curriculum_textbooks_pkey PRIMARY KEY (id);


--
-- Name: identity_accounts identity_accounts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.identity_accounts
    ADD CONSTRAINT identity_accounts_pkey PRIMARY KEY (id);


--
-- Name: identity_naming_conventions identity_naming_conventions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.identity_naming_conventions
    ADD CONSTRAINT identity_naming_conventions_pkey PRIMARY KEY (id);


--
-- Name: identity_wechat_accounts identity_wechat_accounts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.identity_wechat_accounts
    ADD CONSTRAINT identity_wechat_accounts_pkey PRIMARY KEY (id);


--
-- Name: learning_attempt_item_key_migration_backup learning_attempt_item_key_migration_backup_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_attempt_item_key_migration_backup
    ADD CONSTRAINT learning_attempt_item_key_migration_backup_pkey PRIMARY KEY (migration_key, attempt_id);


--
-- Name: learning_class_study_plans learning_class_study_plans_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_class_study_plans
    ADD CONSTRAINT learning_class_study_plans_pkey PRIMARY KEY (id);


--
-- Name: learning_data_migrations learning_data_migrations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_data_migrations
    ADD CONSTRAINT learning_data_migrations_pkey PRIMARY KEY (migration_key);


--
-- Name: learning_exam_questions learning_exam_questions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_exam_questions
    ADD CONSTRAINT learning_exam_questions_pkey PRIMARY KEY (id);


--
-- Name: learning_exam_types learning_exam_types_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_exam_types
    ADD CONSTRAINT learning_exam_types_pkey PRIMARY KEY (id);


--
-- Name: learning_exams learning_exams_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_exams
    ADD CONSTRAINT learning_exams_pkey PRIMARY KEY (id);


--
-- Name: learning_historical_judgement_backfill_backup learning_historical_judgement_backfill_backup_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_historical_judgement_backfill_backup
    ADD CONSTRAINT learning_historical_judgement_backfill_backup_pkey PRIMARY KEY (migration_key, attempt_id);


--
-- Name: learning_historical_judgement_backfill_backup learning_historical_judgement_migration_key_student_id_pape_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_historical_judgement_backfill_backup
    ADD CONSTRAINT learning_historical_judgement_migration_key_student_id_pape_key UNIQUE (migration_key, student_id, paper_id, item_key);


--
-- Name: learning_material_id_migration_backup learning_material_id_migration_backup_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_material_id_migration_backup
    ADD CONSTRAINT learning_material_id_migration_backup_pkey PRIMARY KEY (migration_key, table_name, row_id);


--
-- Name: learning_mistake_book_items learning_mistake_book_items_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_mistake_book_items
    ADD CONSTRAINT learning_mistake_book_items_pkey PRIMARY KEY (id);


--
-- Name: learning_mistake_books learning_mistake_books_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_mistake_books
    ADD CONSTRAINT learning_mistake_books_pkey PRIMARY KEY (id);


--
-- Name: learning_paper_generation_jobs learning_paper_generation_jobs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_paper_generation_jobs
    ADD CONSTRAINT learning_paper_generation_jobs_pkey PRIMARY KEY (id);


--
-- Name: learning_paper_knowledge_selections learning_paper_knowledge_sele_student_id_knowledge_point_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_paper_knowledge_selections
    ADD CONSTRAINT learning_paper_knowledge_sele_student_id_knowledge_point_id_key UNIQUE (student_id, knowledge_point_id, strategy, selection_batch_id);


--
-- Name: learning_paper_knowledge_selections learning_paper_knowledge_selections_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_paper_knowledge_selections
    ADD CONSTRAINT learning_paper_knowledge_selections_pkey PRIMARY KEY (id);


--
-- Name: learning_practice_book_items learning_practice_book_items_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_practice_book_items
    ADD CONSTRAINT learning_practice_book_items_pkey PRIMARY KEY (id);


--
-- Name: learning_practice_books learning_practice_books_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_practice_books
    ADD CONSTRAINT learning_practice_books_pkey PRIMARY KEY (id);


--
-- Name: learning_practice_sessions learning_practice_sessions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_practice_sessions
    ADD CONSTRAINT learning_practice_sessions_pkey PRIMARY KEY (id);


--
-- Name: learning_student_exam_question_results learning_student_exam_question_results_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_student_exam_question_results
    ADD CONSTRAINT learning_student_exam_question_results_pkey PRIMARY KEY (id);


--
-- Name: learning_student_exam_records learning_student_exam_records_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_student_exam_records
    ADD CONSTRAINT learning_student_exam_records_pkey PRIMARY KEY (id);


--
-- Name: learning_student_material_completion learning_student_material_completion_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_student_material_completion
    ADD CONSTRAINT learning_student_material_completion_pkey PRIMARY KEY (student_id, paper_id);


--
-- Name: learning_student_paper_mistake_items learning_student_paper_mistake_items_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_student_paper_mistake_items
    ADD CONSTRAINT learning_student_paper_mistake_items_pkey PRIMARY KEY (id);


--
-- Name: learning_student_paper_practice_records learning_student_paper_practice_records_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_student_paper_practice_records
    ADD CONSTRAINT learning_student_paper_practice_records_pkey PRIMARY KEY (id);


--
-- Name: learning_student_question_attempts learning_student_question_attempts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_student_question_attempts
    ADD CONSTRAINT learning_student_question_attempts_pkey PRIMARY KEY (id);


--
-- Name: learning_student_question_pool learning_student_question_pool_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_student_question_pool
    ADD CONSTRAINT learning_student_question_pool_pkey PRIMARY KEY (student_id, question_id);


--
-- Name: learning_study_plan_tasks learning_study_plan_tasks_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_study_plan_tasks
    ADD CONSTRAINT learning_study_plan_tasks_pkey PRIMARY KEY (id);


--
-- Name: learning_study_plans learning_study_plans_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learning_study_plans
    ADD CONSTRAINT learning_study_plans_pkey PRIMARY KEY (id);


--
-- Name: platform_admin_accounts platform_admin_accounts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.platform_admin_accounts
    ADD CONSTRAINT platform_admin_accounts_pkey PRIMARY KEY (id);


--
-- Name: question_bank_album_topics question_bank_album_topics_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.question_bank_album_topics
    ADD CONSTRAINT question_bank_album_topics_pkey PRIMARY KEY (topic_id);


--
-- Name: question_bank_cache_versions question_bank_cache_versions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.question_bank_cache_versions
    ADD CONSTRAINT question_bank_cache_versions_pkey PRIMARY KEY (cache_name);


--
-- Name: question_bank_exam_question_score_rules question_bank_exam_question_score_rules_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.question_bank_exam_question_score_rules
    ADD CONSTRAINT question_bank_exam_question_score_rules_pkey PRIMARY KEY (id);


--
-- Name: question_bank_paper_questions question_bank_paper_questions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.question_bank_paper_questions
    ADD CONSTRAINT question_bank_paper_questions_pkey PRIMARY KEY (paper_id, question_id);


--
-- Name: question_bank_papers question_bank_papers_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.question_bank_papers
    ADD CONSTRAINT question_bank_papers_pkey PRIMARY KEY (paper_id);


--
-- Name: question_bank_qid_sequences question_bank_qid_sequences_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.question_bank_qid_sequences
    ADD CONSTRAINT question_bank_qid_sequences_pkey PRIMARY KEY (name);


--
-- Name: question_bank_question_knowledge_points question_bank_question_knowledge_points_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.question_bank_question_knowledge_points
    ADD CONSTRAINT question_bank_question_knowledge_points_pkey PRIMARY KEY (question_id, knowledge_point_id);


--
-- Name: question_bank_questions question_bank_questions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.question_bank_questions
    ADD CONSTRAINT question_bank_questions_pkey PRIMARY KEY (id);


--
-- Name: question_bank_recycled_qids question_bank_recycled_qids_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.question_bank_recycled_qids
    ADD CONSTRAINT question_bank_recycled_qids_pkey PRIMARY KEY (qid);


--
-- Name: question_bank_resource_assignments question_bank_resource_assign_source_node_uid_target_type_t_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.question_bank_resource_assignments
    ADD CONSTRAINT question_bank_resource_assign_source_node_uid_target_type_t_key UNIQUE (source_node_uid, target_type, target_id);


--
-- Name: question_bank_resource_assignment_migrations question_bank_resource_assignment_migrations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.question_bank_resource_assignment_migrations
    ADD CONSTRAINT question_bank_resource_assignment_migrations_pkey PRIMARY KEY (migration_key);


--
-- Name: question_bank_resource_assignments question_bank_resource_assignments_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.question_bank_resource_assignments
    ADD CONSTRAINT question_bank_resource_assignments_pkey PRIMARY KEY (id);


--
-- Name: question_bank_resource_copy_events question_bank_resource_copy_events_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.question_bank_resource_copy_events
    ADD CONSTRAINT question_bank_resource_copy_events_pkey PRIMARY KEY (copy_id);


--
-- Name: question_bank_resource_nodes_legacy_unique question_bank_resource_nodes_legacy_unique_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.question_bank_resource_nodes_legacy_unique
    ADD CONSTRAINT question_bank_resource_nodes_legacy_unique_pkey PRIMARY KEY (node_uid);


--
-- Name: question_bank_resource_nodes question_bank_resource_nodes_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.question_bank_resource_nodes
    ADD CONSTRAINT question_bank_resource_nodes_pkey PRIMARY KEY (node_uid);


--
-- Name: question_bank_resource_uids question_bank_resource_uids_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.question_bank_resource_uids
    ADD CONSTRAINT question_bank_resource_uids_pkey PRIMARY KEY (resource_uid);


--
-- Name: question_bank_schema_migrations question_bank_schema_migrations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.question_bank_schema_migrations
    ADD CONSTRAINT question_bank_schema_migrations_pkey PRIMARY KEY (migration_key);


--
-- Name: question_bank_source_chapter_practice question_bank_source_chapter_practice_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.question_bank_source_chapter_practice
    ADD CONSTRAINT question_bank_source_chapter_practice_pkey PRIMARY KEY (id);


--
-- Name: question_bank_source_premium_albums question_bank_source_premium_albums_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.question_bank_source_premium_albums
    ADD CONSTRAINT question_bank_source_premium_albums_pkey PRIMARY KEY (album_id);


--
-- Name: question_bank_subject_question_no_score_rules question_bank_subject_question_no_score_rules_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.question_bank_subject_question_no_score_rules
    ADD CONSTRAINT question_bank_subject_question_no_score_rules_pkey PRIMARY KEY (id);


--
-- Name: question_bank_subject_question_type_score_rules question_bank_subject_question_type_score_rules_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.question_bank_subject_question_type_score_rules
    ADD CONSTRAINT question_bank_subject_question_type_score_rules_pkey PRIMARY KEY (id);


--
-- Name: recitation_ai_capabilities recitation_ai_capabilities_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recitation_ai_capabilities
    ADD CONSTRAINT recitation_ai_capabilities_pkey PRIMARY KEY (capability_code);


--
-- Name: recitation_articles recitation_articles_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recitation_articles
    ADD CONSTRAINT recitation_articles_pkey PRIMARY KEY (id);


--
-- Name: recitation_attempt_events recitation_attempt_events_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recitation_attempt_events
    ADD CONSTRAINT recitation_attempt_events_pkey PRIMARY KEY (id);


--
-- Name: recitation_attempt_recordings recitation_attempt_recordings_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recitation_attempt_recordings
    ADD CONSTRAINT recitation_attempt_recordings_pkey PRIMARY KEY (id);


--
-- Name: recitation_attempt_review_audits recitation_attempt_review_audits_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recitation_attempt_review_audits
    ADD CONSTRAINT recitation_attempt_review_audits_pkey PRIMARY KEY (id);


--
-- Name: recitation_attempts recitation_attempts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recitation_attempts
    ADD CONSTRAINT recitation_attempts_pkey PRIMARY KEY (id);


--
-- Name: recitation_class_student_profiles recitation_class_student_profiles_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recitation_class_student_profiles
    ADD CONSTRAINT recitation_class_student_profiles_pkey PRIMARY KEY (class_id, student_id);


--
-- Name: recitation_segment_evaluations recitation_segment_evaluations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recitation_segment_evaluations
    ADD CONSTRAINT recitation_segment_evaluations_pkey PRIMARY KEY (id);


--
-- Name: recitation_task_students recitation_task_students_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recitation_task_students
    ADD CONSTRAINT recitation_task_students_pkey PRIMARY KEY (task_id, student_id);


--
-- Name: recitation_tasks recitation_tasks_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recitation_tasks
    ADD CONSTRAINT recitation_tasks_pkey PRIMARY KEY (id);


--
-- Name: recitation_voice_verifications recitation_voice_verifications_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recitation_voice_verifications
    ADD CONSTRAINT recitation_voice_verifications_pkey PRIMARY KEY (id);


--
-- Name: school_org_class_student_bind_keys school_org_class_student_bind_keys_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.school_org_class_student_bind_keys
    ADD CONSTRAINT school_org_class_student_bind_keys_pkey PRIMARY KEY (id);


--
-- Name: school_org_class_teacher_bind_keys school_org_class_teacher_bind_keys_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.school_org_class_teacher_bind_keys
    ADD CONSTRAINT school_org_class_teacher_bind_keys_pkey PRIMARY KEY (id);


--
-- Name: school_org_classes school_org_classes_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.school_org_classes
    ADD CONSTRAINT school_org_classes_pkey PRIMARY KEY (id);


--
-- Name: school_org_grades school_org_grades_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.school_org_grades
    ADD CONSTRAINT school_org_grades_pkey PRIMARY KEY (id);


--
-- Name: school_org_regions_cities school_org_regions_cities_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.school_org_regions_cities
    ADD CONSTRAINT school_org_regions_cities_pkey PRIMARY KEY (code);


--
-- Name: school_org_regions_counties school_org_regions_counties_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.school_org_regions_counties
    ADD CONSTRAINT school_org_regions_counties_pkey PRIMARY KEY (code);


--
-- Name: school_org_regions_provinces school_org_regions_provinces_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.school_org_regions_provinces
    ADD CONSTRAINT school_org_regions_provinces_pkey PRIMARY KEY (code);


--
-- Name: school_org_schools school_org_schools_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.school_org_schools
    ADD CONSTRAINT school_org_schools_pkey PRIMARY KEY (id);


--
-- Name: student_bind_keys student_bind_keys_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.student_bind_keys
    ADD CONSTRAINT student_bind_keys_pkey PRIMARY KEY (id);


--
-- Name: student_class_bindings student_class_bindings_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.student_class_bindings
    ADD CONSTRAINT student_class_bindings_pkey PRIMARY KEY (id);


--
-- Name: student_profiles student_profiles_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.student_profiles
    ADD CONSTRAINT student_profiles_pkey PRIMARY KEY (id);


--
-- Name: teacher_class_roles teacher_class_roles_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.teacher_class_roles
    ADD CONSTRAINT teacher_class_roles_pkey PRIMARY KEY (id);


--
-- Name: teacher_profiles teacher_profiles_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.teacher_profiles
    ADD CONSTRAINT teacher_profiles_pkey PRIMARY KEY (id);


--
-- Name: question_bank_formal_revision_flags question_bank_formal_revision_flags_pkey; Type: CONSTRAINT; Schema: review; Owner: -
--

ALTER TABLE ONLY review.question_bank_formal_revision_flags
    ADD CONSTRAINT question_bank_formal_revision_flags_pkey PRIMARY KEY (qid);


--
-- Name: question_bank_hash_review_cases question_bank_hash_review_cases_pkey; Type: CONSTRAINT; Schema: review; Owner: -
--

ALTER TABLE ONLY review.question_bank_hash_review_cases
    ADD CONSTRAINT question_bank_hash_review_cases_pkey PRIMARY KEY (id);


--
-- Name: question_bank_hash_review_reopen_events question_bank_hash_review_reopen_events_pkey; Type: CONSTRAINT; Schema: review; Owner: -
--

ALTER TABLE ONLY review.question_bank_hash_review_reopen_events
    ADD CONSTRAINT question_bank_hash_review_reopen_events_pkey PRIMARY KEY (id);


--
-- Name: question_bank_processing_jobs question_bank_processing_jobs_pkey; Type: CONSTRAINT; Schema: review; Owner: -
--

ALTER TABLE ONLY review.question_bank_processing_jobs
    ADD CONSTRAINT question_bank_processing_jobs_pkey PRIMARY KEY (job_id);


--
-- Name: question_bank_question_sources question_bank_question_sources_pkey; Type: CONSTRAINT; Schema: review; Owner: -
--

ALTER TABLE ONLY review.question_bank_question_sources
    ADD CONSTRAINT question_bank_question_sources_pkey PRIMARY KEY (id);


--
-- Name: question_bank_review_migrations question_bank_review_migrations_pkey; Type: CONSTRAINT; Schema: review; Owner: -
--

ALTER TABLE ONLY review.question_bank_review_migrations
    ADD CONSTRAINT question_bank_review_migrations_pkey PRIMARY KEY (migration_key);


--
-- Name: question_bank_source_ai_generated question_bank_source_ai_generated_pkey; Type: CONSTRAINT; Schema: review; Owner: -
--

ALTER TABLE ONLY review.question_bank_source_ai_generated
    ADD CONSTRAINT question_bank_source_ai_generated_pkey PRIMARY KEY (generation_id);


--
-- Name: question_bank_source_qid_mappings question_bank_source_qid_mappings_pkey; Type: CONSTRAINT; Schema: review; Owner: -
--

ALTER TABLE ONLY review.question_bank_source_qid_mappings
    ADD CONSTRAINT question_bank_source_qid_mappings_pkey PRIMARY KEY (source_qid);


--
-- Name: question_bank_source_user_uploads question_bank_source_user_uploads_pkey; Type: CONSTRAINT; Schema: review; Owner: -
--

ALTER TABLE ONLY review.question_bank_source_user_uploads
    ADD CONSTRAINT question_bank_source_user_uploads_pkey PRIMARY KEY (upload_id);


--
-- Name: question_bank_tmp_qid_recycle_bin question_bank_tmp_qid_recycle_bin_pkey; Type: CONSTRAINT; Schema: review; Owner: -
--

ALTER TABLE ONLY review.question_bank_tmp_qid_recycle_bin
    ADD CONSTRAINT question_bank_tmp_qid_recycle_bin_pkey PRIMARY KEY (tmp_qid);


--
-- Name: question_bank_tmp_qid_sequences question_bank_tmp_qid_sequences_pkey; Type: CONSTRAINT; Schema: review; Owner: -
--

ALTER TABLE ONLY review.question_bank_tmp_qid_sequences
    ADD CONSTRAINT question_bank_tmp_qid_sequences_pkey PRIMARY KEY (name);


--
-- Name: question_bank_upload_batches question_bank_upload_batches_pkey; Type: CONSTRAINT; Schema: review; Owner: -
--

ALTER TABLE ONLY review.question_bank_upload_batches
    ADD CONSTRAINT question_bank_upload_batches_pkey PRIMARY KEY (upload_id);


--
-- Name: question_bank_upload_staging_items question_bank_upload_staging_items_pkey; Type: CONSTRAINT; Schema: review; Owner: -
--

ALTER TABLE ONLY review.question_bank_upload_staging_items
    ADD CONSTRAINT question_bank_upload_staging_items_pkey PRIMARY KEY (id);


--
-- Name: question_bank_user_upload_items question_bank_user_upload_items_pkey; Type: CONSTRAINT; Schema: review; Owner: -
--

ALTER TABLE ONLY review.question_bank_user_upload_items
    ADD CONSTRAINT question_bank_user_upload_items_pkey PRIMARY KEY (item_id);


--
-- Name: review_database_migrations review_database_migrations_pkey; Type: CONSTRAINT; Schema: review; Owner: -
--

ALTER TABLE ONLY review.review_database_migrations
    ADD CONSTRAINT review_database_migrations_pkey PRIMARY KEY (migration_key);


--
-- Name: analytics_class_chapter_mastery analytics_class_chapter_mastery_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.analytics_class_chapter_mastery
    ADD CONSTRAINT analytics_class_chapter_mastery_pkey PRIMARY KEY (class_id, chapter_id);


--
-- Name: analytics_class_section_mastery analytics_class_section_mastery_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.analytics_class_section_mastery
    ADD CONSTRAINT analytics_class_section_mastery_pkey PRIMARY KEY (class_id, section_id);


--
-- Name: analytics_class_textbook_mastery analytics_class_textbook_mastery_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.analytics_class_textbook_mastery
    ADD CONSTRAINT analytics_class_textbook_mastery_pkey PRIMARY KEY (class_id, book_id);


--
-- Name: analytics_demo_student_sessions analytics_demo_student_sessions_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.analytics_demo_student_sessions
    ADD CONSTRAINT analytics_demo_student_sessions_pkey PRIMARY KEY (demo_student_id);


--
-- Name: analytics_mastery_cache_meta analytics_mastery_cache_meta_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.analytics_mastery_cache_meta
    ADD CONSTRAINT analytics_mastery_cache_meta_pkey PRIMARY KEY (cache_key);


--
-- Name: analytics_student_chapter_mastery analytics_student_chapter_mastery_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.analytics_student_chapter_mastery
    ADD CONSTRAINT analytics_student_chapter_mastery_pkey PRIMARY KEY (student_id, chapter_id);


--
-- Name: analytics_student_knowledge_mastery analytics_student_knowledge_mastery_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.analytics_student_knowledge_mastery
    ADD CONSTRAINT analytics_student_knowledge_mastery_pkey PRIMARY KEY (student_id, knowledge_point_id);


--
-- Name: analytics_student_knowledge_question_results analytics_student_knowledge_question_results_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.analytics_student_knowledge_question_results
    ADD CONSTRAINT analytics_student_knowledge_question_results_pkey PRIMARY KEY (student_id, knowledge_point_id, question_id);


--
-- Name: analytics_student_knowledge_question_summary analytics_student_knowledge_question_summary_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.analytics_student_knowledge_question_summary
    ADD CONSTRAINT analytics_student_knowledge_question_summary_pkey PRIMARY KEY (student_id, knowledge_point_id);


--
-- Name: analytics_student_rank_snapshots analytics_student_rank_snapshots_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.analytics_student_rank_snapshots
    ADD CONSTRAINT analytics_student_rank_snapshots_pkey PRIMARY KEY (id);


--
-- Name: analytics_student_section_mastery analytics_student_section_mastery_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.analytics_student_section_mastery
    ADD CONSTRAINT analytics_student_section_mastery_pkey PRIMARY KEY (student_id, section_id);


--
-- Name: analytics_student_textbook_mastery analytics_student_textbook_mastery_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.analytics_student_textbook_mastery
    ADD CONSTRAINT analytics_student_textbook_mastery_pkey PRIMARY KEY (student_id, book_id);


--
-- Name: identity_accounts identity_accounts_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.identity_accounts
    ADD CONSTRAINT identity_accounts_pkey PRIMARY KEY (id);


--
-- Name: identity_wechat_accounts identity_wechat_accounts_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.identity_wechat_accounts
    ADD CONSTRAINT identity_wechat_accounts_pkey PRIMARY KEY (id);


--
-- Name: learning_data_migrations learning_data_migrations_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.learning_data_migrations
    ADD CONSTRAINT learning_data_migrations_pkey PRIMARY KEY (migration_key);


--
-- Name: learning_mistake_book_items learning_mistake_book_items_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.learning_mistake_book_items
    ADD CONSTRAINT learning_mistake_book_items_pkey PRIMARY KEY (id);


--
-- Name: learning_mistake_books learning_mistake_books_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.learning_mistake_books
    ADD CONSTRAINT learning_mistake_books_pkey PRIMARY KEY (id);


--
-- Name: learning_paper_generation_jobs learning_paper_generation_jobs_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.learning_paper_generation_jobs
    ADD CONSTRAINT learning_paper_generation_jobs_pkey PRIMARY KEY (id);


--
-- Name: learning_paper_knowledge_selections learning_paper_knowledge_sele_student_id_knowledge_point_id_key; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.learning_paper_knowledge_selections
    ADD CONSTRAINT learning_paper_knowledge_sele_student_id_knowledge_point_id_key UNIQUE (student_id, knowledge_point_id, strategy, selection_batch_id);


--
-- Name: learning_paper_knowledge_selections learning_paper_knowledge_selections_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.learning_paper_knowledge_selections
    ADD CONSTRAINT learning_paper_knowledge_selections_pkey PRIMARY KEY (id);


--
-- Name: learning_practice_book_items learning_practice_book_items_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.learning_practice_book_items
    ADD CONSTRAINT learning_practice_book_items_pkey PRIMARY KEY (id);


--
-- Name: learning_practice_books learning_practice_books_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.learning_practice_books
    ADD CONSTRAINT learning_practice_books_pkey PRIMARY KEY (id);


--
-- Name: learning_practice_sessions learning_practice_sessions_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.learning_practice_sessions
    ADD CONSTRAINT learning_practice_sessions_pkey PRIMARY KEY (id);


--
-- Name: learning_student_exam_question_results learning_student_exam_question_results_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.learning_student_exam_question_results
    ADD CONSTRAINT learning_student_exam_question_results_pkey PRIMARY KEY (id);


--
-- Name: learning_student_exam_records learning_student_exam_records_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.learning_student_exam_records
    ADD CONSTRAINT learning_student_exam_records_pkey PRIMARY KEY (id);


--
-- Name: learning_student_paper_mistake_items learning_student_paper_mistake_items_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.learning_student_paper_mistake_items
    ADD CONSTRAINT learning_student_paper_mistake_items_pkey PRIMARY KEY (id);


--
-- Name: learning_student_paper_practice_records learning_student_paper_practice_records_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.learning_student_paper_practice_records
    ADD CONSTRAINT learning_student_paper_practice_records_pkey PRIMARY KEY (id);


--
-- Name: learning_student_question_attempts learning_student_question_attempts_id_key; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.learning_student_question_attempts
    ADD CONSTRAINT learning_student_question_attempts_id_key UNIQUE (id);


--
-- Name: learning_student_question_pool learning_student_question_pool_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.learning_student_question_pool
    ADD CONSTRAINT learning_student_question_pool_pkey PRIMARY KEY (student_id, question_id);


--
-- Name: learning_study_plan_tasks learning_study_plan_tasks_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.learning_study_plan_tasks
    ADD CONSTRAINT learning_study_plan_tasks_pkey PRIMARY KEY (id);


--
-- Name: learning_study_plans learning_study_plans_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.learning_study_plans
    ADD CONSTRAINT learning_study_plans_pkey PRIMARY KEY (id);


--
-- Name: question_bank_resource_copy_events question_bank_resource_copy_events_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.question_bank_resource_copy_events
    ADD CONSTRAINT question_bank_resource_copy_events_pkey PRIMARY KEY (copy_id);


--
-- Name: question_bank_resource_nodes question_bank_resource_nodes_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.question_bank_resource_nodes
    ADD CONSTRAINT question_bank_resource_nodes_pkey PRIMARY KEY (node_uid);


--
-- Name: question_bank_resource_uids question_bank_resource_uids_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.question_bank_resource_uids
    ADD CONSTRAINT question_bank_resource_uids_pkey PRIMARY KEY (resource_uid);


--
-- Name: recitation_attempt_recordings recitation_attempt_recordings_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.recitation_attempt_recordings
    ADD CONSTRAINT recitation_attempt_recordings_pkey PRIMARY KEY (id);


--
-- Name: recitation_attempt_review_audits recitation_attempt_review_audits_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.recitation_attempt_review_audits
    ADD CONSTRAINT recitation_attempt_review_audits_pkey PRIMARY KEY (id);


--
-- Name: recitation_attempts recitation_attempts_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.recitation_attempts
    ADD CONSTRAINT recitation_attempts_pkey PRIMARY KEY (id);


--
-- Name: recitation_class_student_profiles recitation_class_student_profiles_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.recitation_class_student_profiles
    ADD CONSTRAINT recitation_class_student_profiles_pkey PRIMARY KEY (class_id, student_id);


--
-- Name: recitation_segment_evaluations recitation_segment_evaluations_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.recitation_segment_evaluations
    ADD CONSTRAINT recitation_segment_evaluations_pkey PRIMARY KEY (id);


--
-- Name: recitation_task_students recitation_task_students_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.recitation_task_students
    ADD CONSTRAINT recitation_task_students_pkey PRIMARY KEY (task_id, student_id);


--
-- Name: recitation_voice_verifications recitation_voice_verifications_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.recitation_voice_verifications
    ADD CONSTRAINT recitation_voice_verifications_pkey PRIMARY KEY (id);


--
-- Name: student_bind_keys student_bind_keys_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.student_bind_keys
    ADD CONSTRAINT student_bind_keys_pkey PRIMARY KEY (id);


--
-- Name: student_class_bindings student_class_bindings_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.student_class_bindings
    ADD CONSTRAINT student_class_bindings_pkey PRIMARY KEY (id);


--
-- Name: student_profiles student_profiles_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.student_profiles
    ADD CONSTRAINT student_profiles_pkey PRIMARY KEY (id);


--
-- Name: virtual_student_sync_metadata virtual_student_sync_metadata_pkey; Type: CONSTRAINT; Schema: virtual; Owner: -
--

ALTER TABLE ONLY virtual.virtual_student_sync_metadata
    ADD CONSTRAINT virtual_student_sync_metadata_pkey PRIMARY KEY (student_id);


--
-- Name: idx_ai_teacher_task_books_task; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_ai_teacher_task_books_task ON public.ai_teacher_task_books USING btree (task_id, student_id);


--
-- Name: idx_ai_teacher_tasks_teacher; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_ai_teacher_tasks_teacher ON public.ai_teacher_tasks USING btree (teacher_id, id DESC);


--
-- Name: idx_analytics_class_chapter_mastery_node; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_analytics_class_chapter_mastery_node ON public.analytics_class_chapter_mastery USING btree (chapter_id);


--
-- Name: idx_analytics_class_section_mastery_node; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_analytics_class_section_mastery_node ON public.analytics_class_section_mastery USING btree (section_id);


--
-- Name: idx_analytics_class_textbook_mastery_node; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_analytics_class_textbook_mastery_node ON public.analytics_class_textbook_mastery USING btree (book_id);


--
-- Name: idx_analytics_student_chapter_mastery_node; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_analytics_student_chapter_mastery_node ON public.analytics_student_chapter_mastery USING btree (chapter_id);


--
-- Name: idx_analytics_student_section_mastery_node; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_analytics_student_section_mastery_node ON public.analytics_student_section_mastery USING btree (section_id);


--
-- Name: idx_analytics_student_textbook_mastery_node; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_analytics_student_textbook_mastery_node ON public.analytics_student_textbook_mastery USING btree (book_id);


--
-- Name: idx_askqo_student_source; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_askqo_student_source ON public.analytics_student_knowledge_question_occurrences USING btree (student_id, source_type, source_id);


--
-- Name: idx_class_study_plans_teacher; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_class_study_plans_teacher ON public.learning_class_study_plans USING btree (teacher_id, id DESC);


--
-- Name: idx_learning_plan_student_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_learning_plan_student_date ON public.learning_study_plans USING btree (student_id, start_date DESC);


--
-- Name: idx_learning_plan_task_book; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_learning_plan_task_book ON public.learning_study_plan_tasks USING btree (student_id, practice_book_id, status);


--
-- Name: idx_learning_plan_task_student_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_learning_plan_task_student_date ON public.learning_study_plan_tasks USING btree (student_id, scheduled_date);


--
-- Name: idx_learning_session_content_key; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX idx_learning_session_content_key ON public.learning_practice_sessions USING btree (student_id, entry_method, content_key) WHERE ((entry_method = 'system'::text) AND (content_key IS NOT NULL) AND (content_key <> ''::text));


--
-- Name: idx_learning_session_source_ref; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX idx_learning_session_source_ref ON public.learning_practice_sessions USING btree (student_id, entry_method, source_ref) WHERE ((source_ref IS NOT NULL) AND (source_ref <> ''::text));


--
-- Name: idx_learning_session_student_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_learning_session_student_date ON public.learning_practice_sessions USING btree (student_id, practiced_at DESC);


--
-- Name: idx_mistake_book_qids_paper_question; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_mistake_book_qids_paper_question ON public.learning_mistake_book_items USING btree (paper_id, question_id);


--
-- Name: idx_mistake_book_qids_question_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_mistake_book_qids_question_id ON public.learning_mistake_book_items USING btree (question_id);


--
-- Name: idx_mistake_books_student; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_mistake_books_student ON public.learning_mistake_books USING btree (student_id);


--
-- Name: idx_paper_jobs_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_paper_jobs_status ON public.learning_paper_generation_jobs USING btree (status, strategy, id);


--
-- Name: idx_paper_kp_selection_due; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_paper_kp_selection_due ON public.learning_paper_knowledge_selections USING btree (student_id, subject_id, strategy, next_eligible_at, knowledge_point_id);


--
-- Name: idx_plan_tasks_teacher_plan; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_plan_tasks_teacher_plan ON public.learning_study_plan_tasks USING btree (teacher_plan_id, scheduled_date);


--
-- Name: idx_practice_book_items_book_ord; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_practice_book_items_book_ord ON public.learning_practice_book_items USING btree (book_id, ord);


--
-- Name: idx_practice_book_items_paper_qid; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_practice_book_items_paper_qid ON public.learning_practice_book_items USING btree (paper_id, qid);


--
-- Name: idx_qb_nodes_parent; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_qb_nodes_parent ON public.question_bank_resource_nodes USING btree (parent_node_uid);


--
-- Name: idx_qb_nodes_scope; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_qb_nodes_scope ON public.question_bank_resource_nodes USING btree (bank_scope, owner_type, owner_id);


--
-- Name: idx_qb_nodes_source; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_qb_nodes_source ON public.question_bank_resource_nodes USING btree (source_category);


--
-- Name: idx_qb_recycled_qids_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_qb_recycled_qids_status ON public.question_bank_recycled_qids USING btree (status, qid);


--
-- Name: idx_qb_resource_assignment_target; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_qb_resource_assignment_target ON public.question_bank_resource_assignments USING btree (target_type, target_id);


--
-- Name: idx_qb_resource_uid_lookup; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_qb_resource_uid_lookup ON public.question_bank_resource_uids USING btree (resource_type, resource_table, resource_id);


--
-- Name: idx_question_bank_paper_questions_qid; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_question_bank_paper_questions_qid ON public.question_bank_paper_questions USING btree (qid);


--
-- Name: idx_question_bank_qkp_qid; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_question_bank_qkp_qid ON public.question_bank_question_knowledge_points USING btree (qid);


--
-- Name: idx_question_bank_questions_canonical_paper; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_question_bank_questions_canonical_paper ON public.question_bank_questions USING btree (canonical_paper_id);


--
-- Name: idx_question_bank_questions_hash; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_question_bank_questions_hash ON public.question_bank_questions USING btree (content_hash);


--
-- Name: idx_question_bank_questions_qid; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX idx_question_bank_questions_qid ON public.question_bank_questions USING btree (qid);


--
-- Name: idx_question_bank_questions_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_question_bank_questions_status ON public.question_bank_questions USING btree (status);


--
-- Name: idx_sqa_mistake_book; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_sqa_mistake_book ON public.learning_student_question_attempts USING btree (mistake_book_id);


--
-- Name: idx_sqa_paper; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_sqa_paper ON public.learning_student_question_attempts USING btree (paper_id);


--
-- Name: idx_sqa_student; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_sqa_student ON public.learning_student_question_attempts USING btree (student_id);


--
-- Name: idx_sqa_student_correct; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_sqa_student_correct ON public.learning_student_question_attempts USING btree (student_id, is_correct);


--
-- Name: idx_sqa_student_question; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_sqa_student_question ON public.learning_student_question_attempts USING btree (student_id, question_id, sub_question);


--
-- Name: idx_sqa_submit_batch; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_sqa_submit_batch ON public.learning_student_question_attempts USING btree (submit_batch_id);


--
-- Name: idx_student_bind_keys_one_active_per_student; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX idx_student_bind_keys_one_active_per_student ON public.student_bind_keys USING btree (student_id) WHERE (is_active = 1);


--
-- Name: idx_student_bind_keys_student_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_student_bind_keys_student_id ON public.student_bind_keys USING btree (student_id);


--
-- Name: idx_student_class_class; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_student_class_class ON public.student_class_bindings USING btree (class_id);


--
-- Name: idx_student_class_student; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_student_class_student ON public.student_class_bindings USING btree (student_id);


--
-- Name: idx_student_material_completion_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_student_material_completion_status ON public.learning_student_material_completion USING btree (student_id, is_complete);


--
-- Name: idx_student_paper_mistake_items_paper; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_student_paper_mistake_items_paper ON public.learning_student_paper_mistake_items USING btree (student_id, paper_id);


--
-- Name: idx_student_paper_mistake_items_question; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_student_paper_mistake_items_question ON public.learning_student_paper_mistake_items USING btree (paper_id, question_id);


--
-- Name: idx_student_paper_practice_student; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_student_paper_practice_student ON public.learning_student_paper_practice_records USING btree (student_id, last_practiced_at DESC);


--
-- Name: idx_teacher_class_key_class; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_teacher_class_key_class ON public.school_org_class_teacher_bind_keys USING btree (class_id);


--
-- Name: idx_teacher_class_teacher; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_teacher_class_teacher ON public.teacher_class_roles USING btree (teacher_id);


--
-- Name: idx_user_accounts_phone_unique; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX idx_user_accounts_phone_unique ON public.identity_accounts USING btree (phone) WHERE ((phone IS NOT NULL) AND (phone <> ''::text));


--
-- Name: idx_user_accounts_student_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_user_accounts_student_id ON public.identity_accounts USING btree (student_id);


--
-- Name: public_idx_ai_teacher_task_books_task; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_ai_teacher_task_books_task ON public.ai_teacher_task_books USING btree (task_id, student_id);


--
-- Name: public_idx_ai_teacher_tasks_teacher; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_ai_teacher_tasks_teacher ON public.ai_teacher_tasks USING btree (teacher_id, id);


--
-- Name: public_idx_cbm_book; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_cbm_book ON public.analytics_class_textbook_mastery USING btree (book_id);


--
-- Name: public_idx_cbm_class; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_cbm_class ON public.analytics_class_textbook_mastery USING btree (class_id);


--
-- Name: public_idx_ccm_chapter; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_ccm_chapter ON public.analytics_class_chapter_mastery USING btree (chapter_id);


--
-- Name: public_idx_ccm_class; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_ccm_class ON public.analytics_class_chapter_mastery USING btree (class_id);


--
-- Name: public_idx_chapters_book_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_chapters_book_order ON public.curriculum_textbook_chapters USING btree (book_id, order_num);


--
-- Name: public_idx_classes_grade_subject; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_classes_grade_subject ON public.school_org_classes USING btree (grade_id, subject_id);


--
-- Name: public_idx_classes_school; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_classes_school ON public.school_org_classes USING btree (school_id);


--
-- Name: public_idx_csm_class; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_csm_class ON public.analytics_class_section_mastery USING btree (class_id);


--
-- Name: public_idx_csm_section; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_csm_section ON public.analytics_class_section_mastery USING btree (section_id);


--
-- Name: public_idx_demo_student_sessions_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_demo_student_sessions_created ON public.analytics_demo_student_sessions USING btree (created_at);


--
-- Name: public_idx_exam_question_score_rules_lookup; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_exam_question_score_rules_lookup ON public.question_bank_exam_question_score_rules USING btree (province_code, subject_id, exam_type, paper_type, year, question_no);


--
-- Name: public_idx_exam_question_score_rules_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_exam_question_score_rules_type ON public.question_bank_exam_question_score_rules USING btree (province_code, subject_id, exam_type, paper_type, year, question_type);


--
-- Name: public_idx_exam_questions_exam; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_exam_questions_exam ON public.learning_exam_questions USING btree (exam_id);


--
-- Name: public_idx_kp_parent; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_kp_parent ON public.curriculum_knowledge_points USING btree (parent_id);


--
-- Name: public_idx_kp_subject_grade; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_kp_subject_grade ON public.curriculum_knowledge_points USING btree (subject_id, grade_id);


--
-- Name: public_idx_learning_plan_student_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_learning_plan_student_date ON public.learning_study_plans USING btree (student_id, start_date);


--
-- Name: public_idx_learning_plan_task_book; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_learning_plan_task_book ON public.learning_study_plan_tasks USING btree (student_id, practice_book_id, status);


--
-- Name: public_idx_learning_plan_task_student_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_learning_plan_task_student_date ON public.learning_study_plan_tasks USING btree (student_id, scheduled_date);


--
-- Name: public_idx_learning_session_content_key; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_idx_learning_session_content_key ON public.learning_practice_sessions USING btree (student_id, entry_method, content_key);


--
-- Name: public_idx_learning_session_source_ref; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_idx_learning_session_source_ref ON public.learning_practice_sessions USING btree (student_id, entry_method, source_ref);


--
-- Name: public_idx_learning_session_student_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_learning_session_student_date ON public.learning_practice_sessions USING btree (student_id, practiced_at);


--
-- Name: public_idx_mb_student; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_mb_student ON public.learning_mistake_books USING btree (student_id);


--
-- Name: public_idx_mbq_mistake; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_mbq_mistake ON public.learning_mistake_book_items USING btree (mistake_id);


--
-- Name: public_idx_mistake_book_qids_paper_question; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_mistake_book_qids_paper_question ON public.learning_mistake_book_items USING btree (paper_id, question_id);


--
-- Name: public_idx_mistake_book_qids_question_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_mistake_book_qids_question_id ON public.learning_mistake_book_items USING btree (question_id);


--
-- Name: public_idx_mistake_books_sid_term; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_mistake_books_sid_term ON public.learning_mistake_books USING btree (student_id, term_no);


--
-- Name: public_idx_mistake_books_student; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_mistake_books_student ON public.learning_mistake_books USING btree (student_id);


--
-- Name: public_idx_paper_questions_question_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_paper_questions_question_id ON public.question_bank_paper_questions USING btree (question_id);


--
-- Name: public_idx_pbook_items_book_ord; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_pbook_items_book_ord ON public.learning_practice_book_items USING btree (book_id, ord);


--
-- Name: public_idx_pbook_student; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_pbook_student ON public.learning_practice_books USING btree (student_id, created_at);


--
-- Name: public_idx_practice_book_items_book_ord; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_practice_book_items_book_ord ON public.learning_practice_book_items USING btree (book_id, ord);


--
-- Name: public_idx_practice_book_items_paper_qid; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_practice_book_items_paper_qid ON public.learning_practice_book_items USING btree (paper_id, qid);


--
-- Name: public_idx_practice_books_sid_term; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_practice_books_sid_term ON public.learning_practice_books USING btree (student_id, term_no);


--
-- Name: public_idx_qb_nodes_parent; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_qb_nodes_parent ON public.question_bank_resource_nodes_legacy_unique USING btree (parent_node_uid);


--
-- Name: public_idx_qb_nodes_scope; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_qb_nodes_scope ON public.question_bank_resource_nodes_legacy_unique USING btree (bank_scope, owner_type, owner_id);


--
-- Name: public_idx_qb_nodes_source; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_qb_nodes_source ON public.question_bank_resource_nodes_legacy_unique USING btree (source_category);


--
-- Name: public_idx_qb_recycled_qids_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_qb_recycled_qids_status ON public.question_bank_recycled_qids USING btree (status, qid);


--
-- Name: public_idx_qb_resource_uid_lookup; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_qb_resource_uid_lookup ON public.question_bank_resource_uids USING btree (resource_type, resource_table, resource_id);


--
-- Name: public_idx_qkp_kp; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_qkp_kp ON public.question_bank_question_knowledge_points USING btree (knowledge_point_id);


--
-- Name: public_idx_qkp_q_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_qkp_q_order ON public.question_bank_question_knowledge_points USING btree (question_id, detail_order);


--
-- Name: public_idx_question_bank_paper_questions_node_uid; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_question_bank_paper_questions_node_uid ON public.question_bank_paper_questions USING btree (node_uid);


--
-- Name: public_idx_question_bank_paper_questions_qid; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_question_bank_paper_questions_qid ON public.question_bank_paper_questions USING btree (qid);


--
-- Name: public_idx_question_bank_paper_questions_source_category; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_question_bank_paper_questions_source_category ON public.question_bank_paper_questions USING btree (source_category);


--
-- Name: public_idx_question_bank_papers_node_uid; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_question_bank_papers_node_uid ON public.question_bank_papers USING btree (node_uid);


--
-- Name: public_idx_question_bank_papers_resource_uid; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_question_bank_papers_resource_uid ON public.question_bank_papers USING btree (resource_uid);


--
-- Name: public_idx_question_bank_papers_source_category; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_question_bank_papers_source_category ON public.question_bank_papers USING btree (source_category);


--
-- Name: public_idx_question_bank_qkp_qid; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_question_bank_qkp_qid ON public.question_bank_question_knowledge_points USING btree (qid);


--
-- Name: public_idx_question_bank_questions_hash; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_question_bank_questions_hash ON public.question_bank_questions USING btree (content_hash);


--
-- Name: public_idx_question_bank_questions_qid; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_idx_question_bank_questions_qid ON public.question_bank_questions USING btree (qid);


--
-- Name: public_idx_question_bank_questions_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_question_bank_questions_status ON public.question_bank_questions USING btree (status);


--
-- Name: public_idx_question_bank_resource_nodes_owner; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_question_bank_resource_nodes_owner ON public.question_bank_resource_nodes_legacy_unique USING btree (owner_type, owner_id, node_kind);


--
-- Name: public_idx_question_bank_resource_nodes_parent; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_question_bank_resource_nodes_parent ON public.question_bank_resource_nodes_legacy_unique USING btree (parent_node_uid, sort_order);


--
-- Name: public_idx_question_bank_resource_nodes_source; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_question_bank_resource_nodes_source ON public.question_bank_resource_nodes_legacy_unique USING btree (source_node_uid, source_resource_uid);


--
-- Name: public_idx_question_bank_resource_uids_lookup; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_question_bank_resource_uids_lookup ON public.question_bank_resource_uids USING btree (resource_type, resource_id);


--
-- Name: public_idx_question_bank_resource_uids_parent; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_question_bank_resource_uids_parent ON public.question_bank_resource_uids USING btree (parent_resource_uid);


--
-- Name: public_idx_recitation_articles_catalog; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_recitation_articles_catalog ON public.recitation_articles USING btree (subject_id, grade_id, textbook_id, status);


--
-- Name: public_idx_recitation_articles_payload; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_recitation_articles_payload ON public.recitation_articles USING btree (payload_uri);


--
-- Name: public_idx_recitation_attempt_events_attempt; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_recitation_attempt_events_attempt ON public.recitation_attempt_events USING btree (attempt_id, created_at, id);


--
-- Name: public_idx_recitation_attempts_student; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_recitation_attempts_student ON public.recitation_attempts USING btree (student_id, created_at);


--
-- Name: public_idx_recitation_attempts_task_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_recitation_attempts_task_status ON public.recitation_attempts USING btree (task_id, status);


--
-- Name: public_idx_recitation_class_students_student; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_recitation_class_students_student ON public.recitation_class_student_profiles USING btree (student_id);


--
-- Name: public_idx_recitation_recording_student; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_recitation_recording_student ON public.recitation_attempt_recordings USING btree (student_id, recorded_at);


--
-- Name: public_idx_recitation_review_audit_student; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_recitation_review_audit_student ON public.recitation_attempt_review_audits USING btree (student_id, confirmed_at);


--
-- Name: public_idx_recitation_segment_eval_attempt; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_recitation_segment_eval_attempt ON public.recitation_segment_evaluations USING btree (attempt_ref, is_current, segment_order);


--
-- Name: public_idx_recitation_segment_eval_student; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_recitation_segment_eval_student ON public.recitation_segment_evaluations USING btree (student_id, evaluated_at);


--
-- Name: public_idx_recitation_task_students_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_recitation_task_students_status ON public.recitation_task_students USING btree (task_id, status, order_num);


--
-- Name: public_idx_recitation_task_students_student; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_recitation_task_students_student ON public.recitation_task_students USING btree (student_id, task_id);


--
-- Name: public_idx_recitation_tasks_class_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_recitation_tasks_class_status ON public.recitation_tasks USING btree (class_id, status, created_at);


--
-- Name: public_idx_recitation_tasks_teacher; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_recitation_tasks_teacher ON public.recitation_tasks USING btree (teacher_id, created_at);


--
-- Name: public_idx_recitation_voice_verify_attempt; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_recitation_voice_verify_attempt ON public.recitation_voice_verifications USING btree (attempt_ref, created_at);


--
-- Name: public_idx_recitation_voice_verify_student; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_recitation_voice_verify_student ON public.recitation_voice_verifications USING btree (student_id, verified_at);


--
-- Name: public_idx_schools_bind_key_unique; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_idx_schools_bind_key_unique ON public.school_org_schools USING btree (bind_key);


--
-- Name: public_idx_schools_name_unique; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_idx_schools_name_unique ON public.school_org_schools USING btree (name);


--
-- Name: public_idx_schools_region; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_schools_region ON public.school_org_schools USING btree (province_code, city_code, county_code);


--
-- Name: public_idx_sections_chapter_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_sections_chapter_order ON public.curriculum_textbook_sections USING btree (chapter_id, order_num);


--
-- Name: public_idx_sed_eqid; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_sed_eqid ON public.learning_student_exam_question_results USING btree (exam_question_id);


--
-- Name: public_idx_sed_record; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_sed_record ON public.learning_student_exam_question_results USING btree (record_id);


--
-- Name: public_idx_ser_student_exam; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_ser_student_exam ON public.learning_student_exam_records USING btree (student_id, exam_id);


--
-- Name: public_idx_skql_kp_qid; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_skql_kp_qid ON public.analytics_student_knowledge_question_results USING btree (knowledge_point_id, question_id);


--
-- Name: public_idx_skql_stu_kp; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_skql_stu_kp ON public.analytics_student_knowledge_question_results USING btree (student_id, knowledge_point_id);


--
-- Name: public_idx_sqa_mistake_book; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_sqa_mistake_book ON public.learning_student_question_attempts USING btree (mistake_book_id);


--
-- Name: public_idx_sqa_paper; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_sqa_paper ON public.learning_student_question_attempts USING btree (paper_id);


--
-- Name: public_idx_sqa_student; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_sqa_student ON public.learning_student_question_attempts USING btree (student_id);


--
-- Name: public_idx_sqa_student_correct; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_sqa_student_correct ON public.learning_student_question_attempts USING btree (student_id, is_correct);


--
-- Name: public_idx_sqa_student_question; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_sqa_student_question ON public.learning_student_question_attempts USING btree (student_id, question_id, sub_question);


--
-- Name: public_idx_sqa_submit_batch; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_sqa_submit_batch ON public.learning_student_question_attempts USING btree (submit_batch_id);


--
-- Name: public_idx_sqnsr_subject_no; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_sqnsr_subject_no ON public.question_bank_subject_question_no_score_rules USING btree (subject_id, question_no);


--
-- Name: public_idx_sqp_student; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_sqp_student ON public.learning_student_question_pool USING btree (student_id, status);


--
-- Name: public_idx_sqtsr_subject_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_sqtsr_subject_type ON public.question_bank_subject_question_type_score_rules USING btree (subject_id, question_type);


--
-- Name: public_idx_srs_class; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_srs_class ON public.analytics_student_rank_snapshots USING btree (class_id, snapshot_name);


--
-- Name: public_idx_srs_exam; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_srs_exam ON public.analytics_student_rank_snapshots USING btree (exam_id);


--
-- Name: public_idx_srs_grade; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_srs_grade ON public.analytics_student_rank_snapshots USING btree (grade_id, snapshot_name);


--
-- Name: public_idx_srs_snapshot_student; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_srs_snapshot_student ON public.analytics_student_rank_snapshots USING btree (snapshot_name, student_id);


--
-- Name: public_idx_srs_snapshot_subject; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_srs_snapshot_subject ON public.analytics_student_rank_snapshots USING btree (snapshot_name, subject_id);


--
-- Name: public_idx_student_bind_keys_one_active_per_student; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_idx_student_bind_keys_one_active_per_student ON public.student_bind_keys USING btree (student_id);


--
-- Name: public_idx_student_bind_keys_student_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_student_bind_keys_student_id ON public.student_bind_keys USING btree (student_id);


--
-- Name: public_idx_student_class_class; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_student_class_class ON public.student_class_bindings USING btree (class_id);


--
-- Name: public_idx_student_class_student; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_student_class_student ON public.student_class_bindings USING btree (student_id);


--
-- Name: public_idx_student_paper_mistake_items_paper; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_student_paper_mistake_items_paper ON public.learning_student_paper_mistake_items USING btree (student_id, paper_id);


--
-- Name: public_idx_student_paper_mistake_items_question; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_student_paper_mistake_items_question ON public.learning_student_paper_mistake_items USING btree (paper_id, question_id);


--
-- Name: public_idx_student_paper_practice_student; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_student_paper_practice_student ON public.learning_student_paper_practice_records USING btree (student_id, last_practiced_at);


--
-- Name: public_idx_students_class; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_students_class ON public.student_profiles USING btree (class_id);


--
-- Name: public_idx_teacher_class_key_class; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_teacher_class_key_class ON public.school_org_class_teacher_bind_keys USING btree (class_id);


--
-- Name: public_idx_teacher_class_teacher; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_teacher_class_teacher ON public.teacher_class_roles USING btree (teacher_id);


--
-- Name: public_idx_teachers_school; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_teachers_school ON public.teacher_profiles USING btree (school_id);


--
-- Name: public_idx_teachers_subject; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_teachers_subject ON public.teacher_profiles USING btree (subject_id);


--
-- Name: public_idx_user_accounts_phone_unique; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_idx_user_accounts_phone_unique ON public.identity_accounts USING btree (phone);


--
-- Name: public_idx_user_accounts_student_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX public_idx_user_accounts_student_id ON public.identity_accounts USING btree (student_id);


--
-- Name: public_sqlite_autoindex_identity_accounts_1; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_identity_accounts_1 ON public.identity_accounts USING btree (account_key);


--
-- Name: public_sqlite_autoindex_identity_naming_conventions_1; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_identity_naming_conventions_1 ON public.identity_naming_conventions USING btree (rule_code);


--
-- Name: public_sqlite_autoindex_learning_exam_types_1; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_learning_exam_types_1 ON public.learning_exam_types USING btree (type_key);


--
-- Name: public_sqlite_autoindex_learning_mistake_book_items_1; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_learning_mistake_book_items_1 ON public.learning_mistake_book_items USING btree (mistake_id, qid);


--
-- Name: public_sqlite_autoindex_learning_mistake_books_1; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_learning_mistake_books_1 ON public.learning_mistake_books USING btree (student_id, name, source, assigned_date);


--
-- Name: public_sqlite_autoindex_learning_practice_book_items_1; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_learning_practice_book_items_1 ON public.learning_practice_book_items USING btree (book_id, qid);


--
-- Name: public_sqlite_autoindex_learning_student_paper_mistake_items_1; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_learning_student_paper_mistake_items_1 ON public.learning_student_paper_mistake_items USING btree (student_id, paper_id, item_key);


--
-- Name: public_sqlite_autoindex_learning_student_paper_practice_records; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_learning_student_paper_practice_records ON public.learning_student_paper_practice_records USING btree (student_id, paper_id);


--
-- Name: public_sqlite_autoindex_learning_student_question_attempts_1; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_learning_student_question_attempts_1 ON public.learning_student_question_attempts USING btree (student_id, paper_id, question_id, sub_question, attempt_no);


--
-- Name: public_sqlite_autoindex_platform_admin_accounts_1; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_platform_admin_accounts_1 ON public.platform_admin_accounts USING btree (username);


--
-- Name: public_sqlite_autoindex_question_bank_exam_question_score_rules; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_question_bank_exam_question_score_rules ON public.question_bank_exam_question_score_rules USING btree (province_code, subject_id, exam_type, paper_type, year, question_no);


--
-- Name: public_sqlite_autoindex_question_bank_questions_1; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_question_bank_questions_1 ON public.question_bank_questions USING btree (qid);


--
-- Name: public_sqlite_autoindex_question_bank_resource_nodes_legacy_uni; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_question_bank_resource_nodes_legacy_uni ON public.question_bank_resource_nodes_legacy_unique USING btree (node_kind, resource_table, resource_id);


--
-- Name: public_sqlite_autoindex_question_bank_resource_uids_2; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_question_bank_resource_uids_2 ON public.question_bank_resource_uids USING btree (resource_type, resource_table, resource_id);


--
-- Name: public_sqlite_autoindex_question_bank_subject_question_no_score; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_question_bank_subject_question_no_score ON public.question_bank_subject_question_no_score_rules USING btree (subject_id, question_no);


--
-- Name: public_sqlite_autoindex_question_bank_subject_question_type_sco; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_question_bank_subject_question_type_sco ON public.question_bank_subject_question_type_score_rules USING btree (subject_id, question_type);


--
-- Name: public_sqlite_autoindex_recitation_attempt_recordings_1; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_recitation_attempt_recordings_1 ON public.recitation_attempt_recordings USING btree (attempt_ref);


--
-- Name: public_sqlite_autoindex_recitation_attempt_review_audits_1; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_recitation_attempt_review_audits_1 ON public.recitation_attempt_review_audits USING btree (attempt_ref);


--
-- Name: public_sqlite_autoindex_recitation_attempts_1; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_recitation_attempts_1 ON public.recitation_attempts USING btree (task_id, student_id, attempt_num);


--
-- Name: public_sqlite_autoindex_recitation_segment_evaluations_1; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_recitation_segment_evaluations_1 ON public.recitation_segment_evaluations USING btree (attempt_ref, segment_id, evaluation_num);


--
-- Name: public_sqlite_autoindex_school_org_class_student_bind_keys_1; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_school_org_class_student_bind_keys_1 ON public.school_org_class_student_bind_keys USING btree (bind_key);


--
-- Name: public_sqlite_autoindex_school_org_class_teacher_bind_keys_1; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_school_org_class_teacher_bind_keys_1 ON public.school_org_class_teacher_bind_keys USING btree (bind_key);


--
-- Name: public_sqlite_autoindex_student_bind_keys_1; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_student_bind_keys_1 ON public.student_bind_keys USING btree (bind_key);


--
-- Name: public_sqlite_autoindex_student_class_bindings_1; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_student_class_bindings_1 ON public.student_class_bindings USING btree (student_id, class_id);


--
-- Name: public_sqlite_autoindex_teacher_class_roles_1; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_teacher_class_roles_1 ON public.teacher_class_roles USING btree (teacher_id, class_id);


--
-- Name: public_sqlite_autoindex_teacher_profiles_1; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_sqlite_autoindex_teacher_profiles_1 ON public.teacher_profiles USING btree (teacher_code);


--
-- Name: public_uq_exam_questions_order; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_uq_exam_questions_order ON public.learning_exam_questions USING btree (exam_id, question_order);


--
-- Name: public_uq_pbook_items_pos; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_uq_pbook_items_pos ON public.learning_practice_book_items USING btree (book_id, ord);


--
-- Name: public_ux_wechat_users_openid; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_ux_wechat_users_openid ON public.identity_wechat_accounts USING btree (openid);


--
-- Name: public_ux_wechat_users_phone; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX public_ux_wechat_users_phone ON public.identity_wechat_accounts USING btree (phone);


--
-- Name: uq_sqa_student_material_question; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_sqa_student_material_question ON public.learning_student_question_attempts USING btree (student_id, paper_id, question_id, sub_question);


--
-- Name: idx_qb_formal_revision_marked_at; Type: INDEX; Schema: review; Owner: -
--

CREATE INDEX idx_qb_formal_revision_marked_at ON review.question_bank_formal_revision_flags USING btree (marked_at DESC, qid);


--
-- Name: idx_qb_hash_review_status; Type: INDEX; Schema: review; Owner: -
--

CREATE INDEX idx_qb_hash_review_status ON review.question_bank_hash_review_cases USING btree (status, id);


--
-- Name: idx_qb_processing_jobs_upload; Type: INDEX; Schema: review; Owner: -
--

CREATE INDEX idx_qb_processing_jobs_upload ON review.question_bank_processing_jobs USING btree (upload_id, created_at DESC);


--
-- Name: idx_qb_question_sources_qid; Type: INDEX; Schema: review; Owner: -
--

CREATE INDEX idx_qb_question_sources_qid ON review.question_bank_question_sources USING btree (qid);


--
-- Name: idx_qb_source_qid_mappings_qid; Type: INDEX; Schema: review; Owner: -
--

CREATE INDEX idx_qb_source_qid_mappings_qid ON review.question_bank_source_qid_mappings USING btree (qid);


--
-- Name: idx_qb_upload_staging_formal_reviewed; Type: INDEX; Schema: review; Owner: -
--

CREATE INDEX idx_qb_upload_staging_formal_reviewed ON review.question_bank_upload_staging_items USING btree (formal_qid, reviewed_at DESC, id DESC);


--
-- Name: idx_qb_upload_staging_hash; Type: INDEX; Schema: review; Owner: -
--

CREATE INDEX idx_qb_upload_staging_hash ON review.question_bank_upload_staging_items USING btree (content_hash);


--
-- Name: idx_qb_upload_staging_source_qid; Type: INDEX; Schema: review; Owner: -
--

CREATE INDEX idx_qb_upload_staging_source_qid ON review.question_bank_upload_staging_items USING btree (source_qid, id);


--
-- Name: idx_qb_upload_staging_status; Type: INDEX; Schema: review; Owner: -
--

CREATE INDEX idx_qb_upload_staging_status ON review.question_bank_upload_staging_items USING btree (status);


--
-- Name: idx_qb_upload_staging_upload; Type: INDEX; Schema: review; Owner: -
--

CREATE INDEX idx_qb_upload_staging_upload ON review.question_bank_upload_staging_items USING btree (upload_id, item_order);


--
-- Name: review_idx_qb_formal_revision_marked_at; Type: INDEX; Schema: review; Owner: -
--

CREATE INDEX review_idx_qb_formal_revision_marked_at ON review.question_bank_formal_revision_flags USING btree (marked_at, qid);


--
-- Name: review_idx_qb_hash_review_status; Type: INDEX; Schema: review; Owner: -
--

CREATE INDEX review_idx_qb_hash_review_status ON review.question_bank_hash_review_cases USING btree (status, id);


--
-- Name: review_idx_qb_processing_jobs_upload; Type: INDEX; Schema: review; Owner: -
--

CREATE INDEX review_idx_qb_processing_jobs_upload ON review.question_bank_processing_jobs USING btree (upload_id, created_at);


--
-- Name: review_idx_qb_question_sources_qid; Type: INDEX; Schema: review; Owner: -
--

CREATE INDEX review_idx_qb_question_sources_qid ON review.question_bank_question_sources USING btree (qid);


--
-- Name: review_idx_qb_source_qid_mappings_qid; Type: INDEX; Schema: review; Owner: -
--

CREATE INDEX review_idx_qb_source_qid_mappings_qid ON review.question_bank_source_qid_mappings USING btree (qid);


--
-- Name: review_idx_qb_upload_staging_formal_reviewed; Type: INDEX; Schema: review; Owner: -
--

CREATE INDEX review_idx_qb_upload_staging_formal_reviewed ON review.question_bank_upload_staging_items USING btree (formal_qid, reviewed_at, id);


--
-- Name: review_idx_qb_upload_staging_hash; Type: INDEX; Schema: review; Owner: -
--

CREATE INDEX review_idx_qb_upload_staging_hash ON review.question_bank_upload_staging_items USING btree (content_hash);


--
-- Name: review_idx_qb_upload_staging_source_qid; Type: INDEX; Schema: review; Owner: -
--

CREATE INDEX review_idx_qb_upload_staging_source_qid ON review.question_bank_upload_staging_items USING btree (source_qid, id);


--
-- Name: review_idx_qb_upload_staging_status; Type: INDEX; Schema: review; Owner: -
--

CREATE INDEX review_idx_qb_upload_staging_status ON review.question_bank_upload_staging_items USING btree (status);


--
-- Name: review_idx_qb_upload_staging_upload; Type: INDEX; Schema: review; Owner: -
--

CREATE INDEX review_idx_qb_upload_staging_upload ON review.question_bank_upload_staging_items USING btree (upload_id, item_order);


--
-- Name: review_idx_question_bank_user_upload_items_review; Type: INDEX; Schema: review; Owner: -
--

CREATE INDEX review_idx_question_bank_user_upload_items_review ON review.question_bank_user_upload_items USING btree (review_status);


--
-- Name: review_idx_question_bank_user_upload_items_upload; Type: INDEX; Schema: review; Owner: -
--

CREATE INDEX review_idx_question_bank_user_upload_items_upload ON review.question_bank_user_upload_items USING btree (upload_id, item_order);


--
-- Name: review_sqlite_autoindex_question_bank_hash_review_cases_1; Type: INDEX; Schema: review; Owner: -
--

CREATE UNIQUE INDEX review_sqlite_autoindex_question_bank_hash_review_cases_1 ON review.question_bank_hash_review_cases USING btree (source_qid);


--
-- Name: review_sqlite_autoindex_question_bank_question_sources_1; Type: INDEX; Schema: review; Owner: -
--

CREATE UNIQUE INDEX review_sqlite_autoindex_question_bank_question_sources_1 ON review.question_bank_question_sources USING btree (upload_id, tmp_qid);


--
-- Name: review_sqlite_autoindex_question_bank_upload_staging_items_1; Type: INDEX; Schema: review; Owner: -
--

CREATE UNIQUE INDEX review_sqlite_autoindex_question_bank_upload_staging_items_1 ON review.question_bank_upload_staging_items USING btree (tmp_qid);


--
-- Name: idx_analytics_class_chapter_mastery_node; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX idx_analytics_class_chapter_mastery_node ON virtual.analytics_class_chapter_mastery USING btree (chapter_id);


--
-- Name: idx_analytics_class_section_mastery_node; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX idx_analytics_class_section_mastery_node ON virtual.analytics_class_section_mastery USING btree (section_id);


--
-- Name: idx_analytics_class_textbook_mastery_node; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX idx_analytics_class_textbook_mastery_node ON virtual.analytics_class_textbook_mastery USING btree (book_id);


--
-- Name: idx_analytics_student_chapter_mastery_node; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX idx_analytics_student_chapter_mastery_node ON virtual.analytics_student_chapter_mastery USING btree (chapter_id);


--
-- Name: idx_analytics_student_section_mastery_node; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX idx_analytics_student_section_mastery_node ON virtual.analytics_student_section_mastery USING btree (section_id);


--
-- Name: idx_analytics_student_textbook_mastery_node; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX idx_analytics_student_textbook_mastery_node ON virtual.analytics_student_textbook_mastery USING btree (book_id);


--
-- Name: idx_demo_student_sessions_created; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX idx_demo_student_sessions_created ON virtual.analytics_demo_student_sessions USING btree (created_at);


--
-- Name: idx_learning_plan_student_date; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX idx_learning_plan_student_date ON virtual.learning_study_plans USING btree (student_id, start_date DESC);


--
-- Name: idx_learning_plan_task_book; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX idx_learning_plan_task_book ON virtual.learning_study_plan_tasks USING btree (student_id, practice_book_id, status);


--
-- Name: idx_learning_plan_task_student_date; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX idx_learning_plan_task_student_date ON virtual.learning_study_plan_tasks USING btree (student_id, scheduled_date);


--
-- Name: idx_learning_session_source_ref; Type: INDEX; Schema: virtual; Owner: -
--

CREATE UNIQUE INDEX idx_learning_session_source_ref ON virtual.learning_practice_sessions USING btree (student_id, entry_method, source_ref) WHERE ((source_ref IS NOT NULL) AND (source_ref <> ''::text));


--
-- Name: idx_learning_session_student_date; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX idx_learning_session_student_date ON virtual.learning_practice_sessions USING btree (student_id, practiced_at DESC);


--
-- Name: idx_mistake_book_qids_paper_question; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX idx_mistake_book_qids_paper_question ON virtual.learning_mistake_book_items USING btree (paper_id, question_id);


--
-- Name: idx_mistake_book_qids_question_id; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX idx_mistake_book_qids_question_id ON virtual.learning_mistake_book_items USING btree (question_id);


--
-- Name: idx_mistake_books_student; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX idx_mistake_books_student ON virtual.learning_mistake_books USING btree (student_id);


--
-- Name: idx_paper_jobs_status; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX idx_paper_jobs_status ON virtual.learning_paper_generation_jobs USING btree (status, strategy, id);


--
-- Name: idx_paper_kp_selection_due; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX idx_paper_kp_selection_due ON virtual.learning_paper_knowledge_selections USING btree (student_id, subject_id, strategy, next_eligible_at, knowledge_point_id);


--
-- Name: idx_practice_book_items_book_ord; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX idx_practice_book_items_book_ord ON virtual.learning_practice_book_items USING btree (book_id, ord);


--
-- Name: idx_practice_book_items_paper_qid; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX idx_practice_book_items_paper_qid ON virtual.learning_practice_book_items USING btree (paper_id, qid);


--
-- Name: idx_sqa_mistake_book; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX idx_sqa_mistake_book ON virtual.learning_student_question_attempts USING btree (mistake_book_id);


--
-- Name: idx_sqa_paper; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX idx_sqa_paper ON virtual.learning_student_question_attempts USING btree (paper_id);


--
-- Name: idx_sqa_student; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX idx_sqa_student ON virtual.learning_student_question_attempts USING btree (student_id);


--
-- Name: idx_sqa_student_correct; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX idx_sqa_student_correct ON virtual.learning_student_question_attempts USING btree (student_id, is_correct);


--
-- Name: idx_sqa_student_question; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX idx_sqa_student_question ON virtual.learning_student_question_attempts USING btree (student_id, question_id, sub_question);


--
-- Name: idx_sqa_submit_batch; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX idx_sqa_submit_batch ON virtual.learning_student_question_attempts USING btree (submit_batch_id);


--
-- Name: uq_sqa_student_material_question; Type: INDEX; Schema: virtual; Owner: -
--

CREATE UNIQUE INDEX uq_sqa_student_material_question ON virtual.learning_student_question_attempts USING btree (student_id, paper_id, question_id, sub_question);


--
-- Name: virtual_idx_demo_student_sessions_created; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_demo_student_sessions_created ON virtual.analytics_demo_student_sessions USING btree (created_at);


--
-- Name: virtual_idx_learning_plan_student_date; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_learning_plan_student_date ON virtual.learning_study_plans USING btree (student_id, start_date);


--
-- Name: virtual_idx_learning_plan_task_book; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_learning_plan_task_book ON virtual.learning_study_plan_tasks USING btree (student_id, practice_book_id, status);


--
-- Name: virtual_idx_learning_plan_task_student_date; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_learning_plan_task_student_date ON virtual.learning_study_plan_tasks USING btree (student_id, scheduled_date);


--
-- Name: virtual_idx_learning_session_content_key; Type: INDEX; Schema: virtual; Owner: -
--

CREATE UNIQUE INDEX virtual_idx_learning_session_content_key ON virtual.learning_practice_sessions USING btree (student_id, entry_method, content_key);


--
-- Name: virtual_idx_learning_session_source_ref; Type: INDEX; Schema: virtual; Owner: -
--

CREATE UNIQUE INDEX virtual_idx_learning_session_source_ref ON virtual.learning_practice_sessions USING btree (student_id, entry_method, source_ref);


--
-- Name: virtual_idx_learning_session_student_date; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_learning_session_student_date ON virtual.learning_practice_sessions USING btree (student_id, practiced_at);


--
-- Name: virtual_idx_mb_student; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_mb_student ON virtual.learning_mistake_books USING btree (student_id);


--
-- Name: virtual_idx_mbq_mistake; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_mbq_mistake ON virtual.learning_mistake_book_items USING btree (mistake_id);


--
-- Name: virtual_idx_mistake_book_qids_paper_question; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_mistake_book_qids_paper_question ON virtual.learning_mistake_book_items USING btree (paper_id, question_id);


--
-- Name: virtual_idx_mistake_book_qids_question_id; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_mistake_book_qids_question_id ON virtual.learning_mistake_book_items USING btree (question_id);


--
-- Name: virtual_idx_mistake_books_sid_term; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_mistake_books_sid_term ON virtual.learning_mistake_books USING btree (student_id, term_no);


--
-- Name: virtual_idx_mistake_books_student; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_mistake_books_student ON virtual.learning_mistake_books USING btree (student_id);


--
-- Name: virtual_idx_pbook_items_book_ord; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_pbook_items_book_ord ON virtual.learning_practice_book_items USING btree (book_id, ord);


--
-- Name: virtual_idx_pbook_student; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_pbook_student ON virtual.learning_practice_books USING btree (student_id, created_at);


--
-- Name: virtual_idx_practice_book_items_book_ord; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_practice_book_items_book_ord ON virtual.learning_practice_book_items USING btree (book_id, ord);


--
-- Name: virtual_idx_practice_book_items_paper_qid; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_practice_book_items_paper_qid ON virtual.learning_practice_book_items USING btree (paper_id, qid);


--
-- Name: virtual_idx_practice_books_sid_term; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_practice_books_sid_term ON virtual.learning_practice_books USING btree (student_id, term_no);


--
-- Name: virtual_idx_qb_resource_uid_lookup; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_qb_resource_uid_lookup ON virtual.question_bank_resource_uids USING btree (resource_type, resource_table, resource_id);


--
-- Name: virtual_idx_question_bank_resource_uids_lookup; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_question_bank_resource_uids_lookup ON virtual.question_bank_resource_uids USING btree (resource_type, resource_id);


--
-- Name: virtual_idx_question_bank_resource_uids_parent; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_question_bank_resource_uids_parent ON virtual.question_bank_resource_uids USING btree (parent_resource_uid);


--
-- Name: virtual_idx_recitation_attempts_student; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_recitation_attempts_student ON virtual.recitation_attempts USING btree (student_id, created_at);


--
-- Name: virtual_idx_recitation_attempts_task_status; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_recitation_attempts_task_status ON virtual.recitation_attempts USING btree (task_id, status);


--
-- Name: virtual_idx_recitation_class_students_student; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_recitation_class_students_student ON virtual.recitation_class_student_profiles USING btree (student_id);


--
-- Name: virtual_idx_recitation_recording_student; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_recitation_recording_student ON virtual.recitation_attempt_recordings USING btree (student_id, recorded_at);


--
-- Name: virtual_idx_recitation_review_audit_student; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_recitation_review_audit_student ON virtual.recitation_attempt_review_audits USING btree (student_id, confirmed_at);


--
-- Name: virtual_idx_recitation_segment_eval_attempt; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_recitation_segment_eval_attempt ON virtual.recitation_segment_evaluations USING btree (attempt_ref, is_current, segment_order);


--
-- Name: virtual_idx_recitation_segment_eval_student; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_recitation_segment_eval_student ON virtual.recitation_segment_evaluations USING btree (student_id, evaluated_at);


--
-- Name: virtual_idx_recitation_task_students_status; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_recitation_task_students_status ON virtual.recitation_task_students USING btree (task_id, status, order_num);


--
-- Name: virtual_idx_recitation_task_students_student; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_recitation_task_students_student ON virtual.recitation_task_students USING btree (student_id, task_id);


--
-- Name: virtual_idx_recitation_voice_verify_attempt; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_recitation_voice_verify_attempt ON virtual.recitation_voice_verifications USING btree (attempt_ref, created_at);


--
-- Name: virtual_idx_recitation_voice_verify_student; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_recitation_voice_verify_student ON virtual.recitation_voice_verifications USING btree (student_id, verified_at);


--
-- Name: virtual_idx_sed_eqid; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_sed_eqid ON virtual.learning_student_exam_question_results USING btree (exam_question_id);


--
-- Name: virtual_idx_sed_record; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_sed_record ON virtual.learning_student_exam_question_results USING btree (record_id);


--
-- Name: virtual_idx_ser_student_exam; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_ser_student_exam ON virtual.learning_student_exam_records USING btree (student_id, exam_id);


--
-- Name: virtual_idx_skql_kp_qid; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_skql_kp_qid ON virtual.analytics_student_knowledge_question_results USING btree (knowledge_point_id, question_id);


--
-- Name: virtual_idx_skql_stu_kp; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_skql_stu_kp ON virtual.analytics_student_knowledge_question_results USING btree (student_id, knowledge_point_id);


--
-- Name: virtual_idx_sqa_mistake_book; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_sqa_mistake_book ON virtual.learning_student_question_attempts USING btree (mistake_book_id);


--
-- Name: virtual_idx_sqa_paper; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_sqa_paper ON virtual.learning_student_question_attempts USING btree (paper_id);


--
-- Name: virtual_idx_sqa_student; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_sqa_student ON virtual.learning_student_question_attempts USING btree (student_id);


--
-- Name: virtual_idx_sqa_student_correct; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_sqa_student_correct ON virtual.learning_student_question_attempts USING btree (student_id, is_correct);


--
-- Name: virtual_idx_sqa_student_question; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_sqa_student_question ON virtual.learning_student_question_attempts USING btree (student_id, question_id, sub_question);


--
-- Name: virtual_idx_sqa_submit_batch; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_sqa_submit_batch ON virtual.learning_student_question_attempts USING btree (submit_batch_id);


--
-- Name: virtual_idx_sqp_student; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_sqp_student ON virtual.learning_student_question_pool USING btree (student_id, status);


--
-- Name: virtual_idx_srs_class; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_srs_class ON virtual.analytics_student_rank_snapshots USING btree (class_id, snapshot_name);


--
-- Name: virtual_idx_srs_exam; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_srs_exam ON virtual.analytics_student_rank_snapshots USING btree (exam_id);


--
-- Name: virtual_idx_srs_grade; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_srs_grade ON virtual.analytics_student_rank_snapshots USING btree (grade_id, snapshot_name);


--
-- Name: virtual_idx_srs_snapshot_student; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_srs_snapshot_student ON virtual.analytics_student_rank_snapshots USING btree (snapshot_name, student_id);


--
-- Name: virtual_idx_srs_snapshot_subject; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_srs_snapshot_subject ON virtual.analytics_student_rank_snapshots USING btree (snapshot_name, subject_id);


--
-- Name: virtual_idx_student_bind_keys_one_active_per_student; Type: INDEX; Schema: virtual; Owner: -
--

CREATE UNIQUE INDEX virtual_idx_student_bind_keys_one_active_per_student ON virtual.student_bind_keys USING btree (student_id);


--
-- Name: virtual_idx_student_bind_keys_student_id; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_student_bind_keys_student_id ON virtual.student_bind_keys USING btree (student_id);


--
-- Name: virtual_idx_student_class_class; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_student_class_class ON virtual.student_class_bindings USING btree (class_id);


--
-- Name: virtual_idx_student_class_student; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_student_class_student ON virtual.student_class_bindings USING btree (student_id);


--
-- Name: virtual_idx_student_paper_mistake_items_paper; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_student_paper_mistake_items_paper ON virtual.learning_student_paper_mistake_items USING btree (student_id, paper_id);


--
-- Name: virtual_idx_student_paper_mistake_items_question; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_student_paper_mistake_items_question ON virtual.learning_student_paper_mistake_items USING btree (paper_id, question_id);


--
-- Name: virtual_idx_student_paper_practice_student; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_student_paper_practice_student ON virtual.learning_student_paper_practice_records USING btree (student_id, last_practiced_at);


--
-- Name: virtual_idx_students_class; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_students_class ON virtual.student_profiles USING btree (class_id);


--
-- Name: virtual_idx_user_accounts_phone_unique; Type: INDEX; Schema: virtual; Owner: -
--

CREATE UNIQUE INDEX virtual_idx_user_accounts_phone_unique ON virtual.identity_accounts USING btree (phone);


--
-- Name: virtual_idx_user_accounts_student_id; Type: INDEX; Schema: virtual; Owner: -
--

CREATE INDEX virtual_idx_user_accounts_student_id ON virtual.identity_accounts USING btree (student_id);


--
-- Name: virtual_sqlite_autoindex_identity_accounts_1; Type: INDEX; Schema: virtual; Owner: -
--

CREATE UNIQUE INDEX virtual_sqlite_autoindex_identity_accounts_1 ON virtual.identity_accounts USING btree (account_key);


--
-- Name: virtual_sqlite_autoindex_learning_mistake_book_items_1; Type: INDEX; Schema: virtual; Owner: -
--

CREATE UNIQUE INDEX virtual_sqlite_autoindex_learning_mistake_book_items_1 ON virtual.learning_mistake_book_items USING btree (mistake_id, qid);


--
-- Name: virtual_sqlite_autoindex_learning_mistake_books_1; Type: INDEX; Schema: virtual; Owner: -
--

CREATE UNIQUE INDEX virtual_sqlite_autoindex_learning_mistake_books_1 ON virtual.learning_mistake_books USING btree (student_id, name, source, assigned_date);


--
-- Name: virtual_sqlite_autoindex_learning_practice_book_items_1; Type: INDEX; Schema: virtual; Owner: -
--

CREATE UNIQUE INDEX virtual_sqlite_autoindex_learning_practice_book_items_1 ON virtual.learning_practice_book_items USING btree (book_id, qid);


--
-- Name: virtual_sqlite_autoindex_learning_student_paper_mistake_items_1; Type: INDEX; Schema: virtual; Owner: -
--

CREATE UNIQUE INDEX virtual_sqlite_autoindex_learning_student_paper_mistake_items_1 ON virtual.learning_student_paper_mistake_items USING btree (student_id, paper_id, item_key);


--
-- Name: virtual_sqlite_autoindex_learning_student_paper_practice_record; Type: INDEX; Schema: virtual; Owner: -
--

CREATE UNIQUE INDEX virtual_sqlite_autoindex_learning_student_paper_practice_record ON virtual.learning_student_paper_practice_records USING btree (student_id, paper_id);


--
-- Name: virtual_sqlite_autoindex_question_bank_resource_uids_2; Type: INDEX; Schema: virtual; Owner: -
--

CREATE UNIQUE INDEX virtual_sqlite_autoindex_question_bank_resource_uids_2 ON virtual.question_bank_resource_uids USING btree (resource_type, resource_table, resource_id);


--
-- Name: virtual_sqlite_autoindex_recitation_attempt_recordings_1; Type: INDEX; Schema: virtual; Owner: -
--

CREATE UNIQUE INDEX virtual_sqlite_autoindex_recitation_attempt_recordings_1 ON virtual.recitation_attempt_recordings USING btree (attempt_ref);


--
-- Name: virtual_sqlite_autoindex_recitation_attempt_review_audits_1; Type: INDEX; Schema: virtual; Owner: -
--

CREATE UNIQUE INDEX virtual_sqlite_autoindex_recitation_attempt_review_audits_1 ON virtual.recitation_attempt_review_audits USING btree (attempt_ref);


--
-- Name: virtual_sqlite_autoindex_recitation_attempts_1; Type: INDEX; Schema: virtual; Owner: -
--

CREATE UNIQUE INDEX virtual_sqlite_autoindex_recitation_attempts_1 ON virtual.recitation_attempts USING btree (task_id, student_id, attempt_num);


--
-- Name: virtual_sqlite_autoindex_recitation_segment_evaluations_1; Type: INDEX; Schema: virtual; Owner: -
--

CREATE UNIQUE INDEX virtual_sqlite_autoindex_recitation_segment_evaluations_1 ON virtual.recitation_segment_evaluations USING btree (attempt_ref, segment_id, evaluation_num);


--
-- Name: virtual_sqlite_autoindex_student_bind_keys_1; Type: INDEX; Schema: virtual; Owner: -
--

CREATE UNIQUE INDEX virtual_sqlite_autoindex_student_bind_keys_1 ON virtual.student_bind_keys USING btree (bind_key);


--
-- Name: virtual_sqlite_autoindex_student_class_bindings_1; Type: INDEX; Schema: virtual; Owner: -
--

CREATE UNIQUE INDEX virtual_sqlite_autoindex_student_class_bindings_1 ON virtual.student_class_bindings USING btree (student_id, class_id);


--
-- Name: virtual_uq_pbook_items_pos; Type: INDEX; Schema: virtual; Owner: -
--

CREATE UNIQUE INDEX virtual_uq_pbook_items_pos ON virtual.learning_practice_book_items USING btree (book_id, ord);


--
-- Name: virtual_ux_wechat_users_openid; Type: INDEX; Schema: virtual; Owner: -
--

CREATE UNIQUE INDEX virtual_ux_wechat_users_openid ON virtual.identity_wechat_accounts USING btree (openid);


--
-- Name: virtual_ux_wechat_users_phone; Type: INDEX; Schema: virtual; Owner: -
--

CREATE UNIQUE INDEX virtual_ux_wechat_users_phone ON virtual.identity_wechat_accounts USING btree (phone);


--
-- Name: question_bank_paper_questions trg_question_bank_paper_questions_candidate_cache_version; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_question_bank_paper_questions_candidate_cache_version AFTER INSERT OR DELETE OR UPDATE ON public.question_bank_paper_questions FOR EACH STATEMENT EXECUTE FUNCTION public.bump_question_bank_candidate_cache_version();


--
-- Name: question_bank_papers trg_question_bank_papers_candidate_cache_version; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_question_bank_papers_candidate_cache_version AFTER INSERT OR DELETE OR UPDATE ON public.question_bank_papers FOR EACH STATEMENT EXECUTE FUNCTION public.bump_question_bank_candidate_cache_version();


--
-- Name: question_bank_question_knowledge_points trg_question_bank_question_knowledge_points_candidate_cache_ver; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_question_bank_question_knowledge_points_candidate_cache_ver AFTER INSERT OR DELETE OR UPDATE ON public.question_bank_question_knowledge_points FOR EACH STATEMENT EXECUTE FUNCTION public.bump_question_bank_candidate_cache_version();


--
-- Name: question_bank_questions trg_question_bank_questions_candidate_cache_version; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_question_bank_questions_candidate_cache_version AFTER INSERT OR DELETE OR UPDATE ON public.question_bank_questions FOR EACH STATEMENT EXECUTE FUNCTION public.bump_question_bank_candidate_cache_version();


--
-- PostgreSQL database dump complete
--

\unrestrict uNfcSG0IxU6ugUzYT8XjhIbwguhmwzhPWcalh5RWH9OWEbw0ebOmgGGX5z3cRaJ


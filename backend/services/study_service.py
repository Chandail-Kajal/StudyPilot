import math
import re
from routers.common import *
from schemas import *


def _schedule_exam_tasks_with_two_revisions(
    plan_id: str,
    topics: List[Dict[str, Any]],
    study_dates: List[str],
    target_date: Any,
    daily_mins: int,
    ai_guidance_by_topic: Optional[Dict[str, Dict[str, Any]]] = None,
) -> List[tuple]:
    """
    Schedules 100% of syllabus topics plus a minimum of 2 spaced revisions (R1 & R2)
    and buffer mock/revision days strictly before target_date.
    """
    today = datetime.now().date()
    days_until_exam = max(2, (target_date - today).days)
    if not study_dates:
        study_dates = [today.strftime("%Y-%m-%d")]
    num_dates = len(study_dates)
    num_topics = len(topics)
    ai_guidance_by_topic = ai_guidance_by_topic or {}

    study_cutoff = datetime.strptime(study_dates[-1], "%Y-%m-%d").date()
    max_rev_date = max(today, target_date - timedelta(days=1))

    slot_cursor: Dict[str, int] = {}
    slots = [
        ("09:00", "09:45"), ("10:00", "10:45"), ("11:15", "12:00"),
        ("14:30", "15:15"), ("15:45", "16:30"), ("17:00", "17:45"),
        ("18:30", "19:15"), ("20:00", "20:45")
    ]

    def alloc_slot(date_str: str, duration_mins: int) -> tuple:
        used = slot_cursor.get(date_str, 0)
        slot_cursor[date_str] = used + 1
        base_start = slots[used % len(slots)][0]
        start_dt = datetime.strptime(base_start, "%H:%M") + timedelta(minutes=(used // len(slots)) * 45)
        if start_dt.hour >= 22:
            start_dt = start_dt.replace(hour=20, minute=0)
        end_dt = start_dt + timedelta(minutes=duration_mins)
        return start_dt.strftime("%H:%M"), end_dt.strftime("%H:%M")

    task_records: List[tuple] = []
    # Distribute topics proportionally across study_dates while respecting daily_mins
    topics_per_day_target = max(1, math.ceil(num_topics / num_dates))

    for i, t in enumerate(topics):
        # Guarantee all topics finish strictly within study_dates
        date_idx = min(num_dates - 1, (i * num_dates) // max(1, num_topics))
        sched_date = study_dates[date_idx]
        diff = (t.get("difficulty") or "medium").lower()
        guide = ai_guidance_by_topic.get(t["topic_id"], {})
        default_class_mins = 65 if diff in ("hard", "advanced") else (30 if diff in ("easy", "basic") else 45)
        class_mins = max(25, min(90, int(guide.get("recommended_minutes") or default_class_mins)))
        prio = guide.get("priority") or (t.get("importance") or ("high" if diff == "hard" else "medium"))
        if str(prio).lower() in ("very_high", "critical"):
            prio = "high"

        s_start, s_end = alloc_slot(sched_date, class_mins)
        focus_note = guide.get("study_focus") or (
            f"Subject: {t['subject_name']}. Interactive class & concept studio for {t['topic_name']}."
        )

        # Session 1: Core Concept / AI Class
        task_records.append((
            "spt_" + secrets.token_hex(6), plan_id, t["topic_id"], sched_date,
            class_mins, prio, "pending", None,
            "class", 0, sched_date, focus_note,
            s_start, s_end, f"AI Class: {t['topic_name']}"
        ))

        # Session 2: Topic Practice Drill
        p_start, p_end = alloc_slot(sched_date, 30)
        task_records.append((
            "spt_" + secrets.token_hex(6), plan_id, t["topic_id"], sched_date,
            30, t.get("importance") or "medium", "pending", None,
            "practice", 0, sched_date,
            f"Topic-wise practice questions & comprehension check for {t['topic_name']}.",
            p_start, p_end, f"Practice Drill: {t['topic_name']}"
        ))

        # Mandatory Revisions before Exam: R1 (Recall) + R2 (Mastery & Speed Drill)
        sched_dt = datetime.strptime(sched_date, "%Y-%m-%d").date()
        remaining_span = max(2, (target_date - sched_dt).days)
        r1_offset = max(1, min(3, remaining_span // 2))
        r1_dt = min(max_rev_date, sched_dt + timedelta(days=r1_offset))
        if r1_dt <= sched_dt and target_date > sched_dt:
            r1_dt = min(target_date - timedelta(days=1), sched_dt + timedelta(days=1))
        r1_str = r1_dt.strftime("%Y-%m-%d")
        r1_start, r1_end = alloc_slot(r1_str, 25)
        task_records.append((
            "spt_" + secrets.token_hex(6), plan_id, t["topic_id"], r1_str,
            25, "medium", "pending", None,
            "revision", 0, r1_str,
            f"Spaced Revision 1 (R1): Active recall & concept check for {t['topic_name']}.",
            r1_start, r1_end, f"Revision 1 (R1): {t['topic_name']}"
        ))

        r2_offset = max(r1_offset + 1, min(8, (remaining_span * 3) // 4))
        r2_dt = min(max_rev_date, sched_dt + timedelta(days=r2_offset))
        if r2_dt <= r1_dt and target_date > r1_dt + timedelta(days=1):
            r2_dt = r1_dt + timedelta(days=1)
        elif r2_dt < r1_dt:
            r2_dt = max_rev_date
        r2_str = r2_dt.strftime("%Y-%m-%d")
        r2_start, r2_end = alloc_slot(r2_str, 25)
        task_records.append((
            "spt_" + secrets.token_hex(6), plan_id, t["topic_id"], r2_str,
            25, "high", "pending", None,
            "revision", 0, r2_str,
            f"Spaced Revision 2 (R2): Timed speed problems & formula retention for {t['topic_name']}.",
            r2_start, r2_end, f"Revision 2 (R2): {t['topic_name']}"
        ))

    # Buffer days comprehensive revision + mock exam blocks before exam
    buffer_curr = study_cutoff + timedelta(days=1)
    rev_count = 1
    while buffer_curr < target_date and topics:
        b_date_str = buffer_curr.strftime("%Y-%m-%d")
        r_start, r_end = alloc_slot(b_date_str, 60)
        task_records.append((
            "spt_" + secrets.token_hex(6), plan_id, topics[0]["topic_id"], b_date_str,
            60, "high", "pending", None,
            "revision", 0, b_date_str,
            f"Final Buffer Comprehensive Revision Session #{rev_count}.",
            r_start, r_end, f"Final Full Revision #{rev_count}"
        ))
        m_start, m_end = alloc_slot(b_date_str, 90)
        task_records.append((
            "spt_" + secrets.token_hex(6), plan_id, topics[-1]["topic_id"], b_date_str,
            90, "high", "pending", None,
            "mock_test", 0, b_date_str,
            f"Full-Syllabus Mock Test & PYP Practice #{rev_count}.",
            m_start, m_end, f"Full Mock Exam #{rev_count}"
        ))
        rev_count += 1
        buffer_curr += timedelta(days=1)

    return task_records


def _build_timetable_summary(exam_row: Any, total_exam_topics: int, tasks: List[Dict[str, Any]]) -> Dict[str, Any]:
    today = datetime.now().date()
    exam_date_str = None
    if exam_row:
        try:
            exam_date_str = exam_row["exam_date"]
        except Exception:
            exam_date_str = exam_row.get("exam_date") if isinstance(exam_row, dict) else None
    try:
        exam_dt = datetime.strptime(str(exam_date_str)[:10], "%Y-%m-%d").date() if exam_date_str else (today + timedelta(days=30))
    except Exception:
        exam_dt = today + timedelta(days=30)
    days_remaining = max(1, (exam_dt - today).days)

    class_tasks = [t for t in tasks if (t.get("activity_type") or "class") in ("class", "ai_class", "learn_concept")]
    rev_tasks = [t for t in tasks if (t.get("activity_type") or "") == "revision"]
    r1_tasks = [t for t in rev_tasks if "(R1)" in (t.get("title") or "") or "Revision 1" in (t.get("title") or "")]
    r2_tasks = [t for t in rev_tasks if "(R2)" in (t.get("title") or "") or "Revision 2" in (t.get("title") or "")]
    covered_topic_ids = {t.get("topic_id") for t in tasks if t.get("topic_id")}

    all_class_dates = {t.get("scheduled_date") for t in class_tasks if t.get("scheduled_date")}
    active_study_dates = {
        t.get("scheduled_date") for t in class_tasks
        if t.get("scheduled_date") and t.get("status") != "completed"
    }
    remaining_class_topics = len({t.get("topic_id") for t in class_tasks if t.get("status") != "completed" and t.get("topic_id")})
    if remaining_class_topics > 0:
        denom_days = max(1, len(active_study_dates) or max(1, days_remaining - 2))
        topics_per_day = round(remaining_class_topics / denom_days, 1)
    else:
        denom_days = max(1, len(all_class_dates) or max(1, days_remaining - 2))
        topics_per_day = round(total_exam_topics / denom_days, 1) if total_exam_topics > 0 else 0.0
    topics_per_day_ceil = max(1, math.ceil(topics_per_day)) if (total_exam_topics > 0 and remaining_class_topics > 0) else (max(1, math.ceil(topics_per_day)) if total_exam_topics > 0 else 0)

    return {
        "exam_date": exam_dt.strftime("%Y-%m-%d"),
        "days_remaining": days_remaining,
        "total_syllabus_topics": total_exam_topics,
        "covered_syllabus_topics": len(covered_topic_ids),
        "topics_per_day": topics_per_day,
        "topics_per_day_target": topics_per_day_ceil,
        "total_revisions_scheduled": len(rev_tasks),
        "r1_total": len(r1_tasks),
        "r1_completed": sum(1 for t in r1_tasks if t.get("status") == "completed"),
        "r2_total": len(r2_tasks),
        "r2_completed": sum(1 for t in r2_tasks if t.get("status") == "completed"),
        "min_revisions_per_topic": 2 if (total_exam_topics > 0 and len(rev_tasks) >= total_exam_topics * 2) else (1 if len(rev_tasks) >= max(1, total_exam_topics) else 0)
    }


def get_study_plan(exam_id: str, user: dict = Depends(get_current_user), auto_reschedule: bool = False):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM exams WHERE id = ? AND user_id = ?", (exam_id, user["id"]))
    exam_row = cursor.fetchone()

    cursor.execute(
        "SELECT * FROM study_plans WHERE user_id = ? AND exam_id = ? AND status = 'active' ORDER BY created_at DESC LIMIT 1",
        (user["id"], exam_id)
    )
    plan = cursor.fetchone()

    cursor.execute("""
        SELECT t.id as topic_id, t.topic_name, t.difficulty, t.importance,
               s.id as subject_id, s.subject_name, s.color as subject_color
        FROM topics t
        JOIN subjects s ON t.subject_id = s.id
        WHERE s.exam_id = ?
        ORDER BY s.display_order ASC, t.display_order ASC
    """, (exam_id,))
    exam_topics = [dict(r) for r in cursor.fetchall()]

    # If no study_plan exists yet, automatically create a full-syllabus plan with 2 revisions per topic
    if not plan and exam_row:
        plan_id = "plan_" + secrets.token_hex(6)
        now_str = datetime.now().isoformat()
        today_dt = datetime.now().date()
        try:
            t_dt = datetime.strptime(str(exam_row["exam_date"])[:10], "%Y-%m-%d").date() if exam_row["exam_date"] else (today_dt + timedelta(days=30))
        except Exception:
            t_dt = today_dt + timedelta(days=30)
        if t_dt <= today_dt + timedelta(days=1):
            t_dt = today_dt + timedelta(days=7)

        buffer_days = max(1, min(4, (t_dt - today_dt).days // 5))
        study_dates = []
        curr = today_dt
        cutoff = max(today_dt, t_dt - timedelta(days=buffer_days))
        while curr <= cutoff:
            study_dates.append(curr.strftime("%Y-%m-%d"))
            curr += timedelta(days=1)

        daily_mins = user.get("goal_mins", 180) or 180
        cursor.execute("""
            INSERT INTO study_plans (id, user_id, exam_id, plan_name, start_date, end_date, daily_study_minutes, status, created_at, buffer_days)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
        """, (plan_id, user["id"], exam_id, f"Plan for {exam_row['exam_name']}", today_dt.strftime("%Y-%m-%d"), t_dt.strftime("%Y-%m-%d"), daily_mins, now_str, buffer_days))

        if exam_topics:
            task_records = _schedule_exam_tasks_with_two_revisions(
                plan_id=plan_id,
                topics=exam_topics,
                study_dates=study_dates,
                target_date=t_dt,
                daily_mins=daily_mins
            )
            cursor.executemany("""
                INSERT INTO study_plan_tasks (
                    id, study_plan_id, topic_id, scheduled_date, estimated_minutes,
                    priority, status, completed_at, activity_type, missed,
                    original_date, notes, start_time, end_time, title
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, task_records)
        conn.commit()
        cursor.execute("SELECT * FROM study_plans WHERE id = ?", (plan_id,))
        plan = cursor.fetchone()
    elif plan and exam_row and exam_topics:
        # Auto-populate empty plans or upgrade untouched legacy 0-revision plans
        cursor.execute("""
            SELECT COUNT(*) as total_cnt,
                   SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) as comp_cnt,
                   SUM(CASE WHEN activity_type = 'revision' THEN 1 ELSE 0 END) as rev_cnt
            FROM study_plan_tasks
            WHERE study_plan_id = ?
        """, (plan["id"],))
        stat_row = cursor.fetchone()
        total_cnt = int((stat_row["total_cnt"] if stat_row else 0) or 0)
        comp_cnt = int((stat_row["comp_cnt"] if stat_row else 0) or 0)
        rev_cnt = int((stat_row["rev_cnt"] if stat_row else 0) or 0)

        if total_cnt == 0 or rev_cnt == 0:
            today_dt = datetime.now().date()
            try:
                t_dt = datetime.strptime(str(exam_row["exam_date"] or plan["end_date"])[:10], "%Y-%m-%d").date()
            except Exception:
                t_dt = today_dt + timedelta(days=30)
            if t_dt <= today_dt + timedelta(days=1):
                t_dt = today_dt + timedelta(days=7)

            # Preserve completion state of any previously completed tasks
            completed_map: Dict[tuple, Any] = {}
            if comp_cnt > 0:
                cursor.execute(
                    "SELECT topic_id, activity_type, completed_at FROM study_plan_tasks WHERE study_plan_id = ? AND status = 'completed'",
                    (plan["id"],)
                )
                for cr in cursor.fetchall():
                    completed_map[(cr["topic_id"], cr["activity_type"] or "class")] = cr["completed_at"]

            buffer_days = max(1, min(4, int(plan["buffer_days"] or max(1, (t_dt - today_dt).days // 5))))
            study_dates = []
            curr = today_dt
            cutoff = max(today_dt, t_dt - timedelta(days=buffer_days))
            while curr <= cutoff:
                study_dates.append(curr.strftime("%Y-%m-%d"))
                curr += timedelta(days=1)

            daily_mins = int(plan["daily_study_minutes"] or user.get("goal_mins", 180) or 180)
            cursor.execute("DELETE FROM study_plan_tasks WHERE study_plan_id = ?", (plan["id"],))
            raw_records = _schedule_exam_tasks_with_two_revisions(
                plan_id=plan["id"],
                topics=exam_topics,
                study_dates=study_dates,
                target_date=t_dt,
                daily_mins=daily_mins
            )
            task_records = []
            for rec in raw_records:
                rec_list = list(rec)
                key = (rec_list[2], rec_list[8])
                if key in completed_map:
                    rec_list[6] = "completed"
                    rec_list[7] = completed_map[key]
                task_records.append(tuple(rec_list))

            cursor.executemany("""
                INSERT INTO study_plan_tasks (
                    id, study_plan_id, topic_id, scheduled_date, estimated_minutes,
                    priority, status, completed_at, activity_type, missed,
                    original_date, notes, start_time, end_time, title
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, task_records)
            cursor.execute(
                "UPDATE study_plans SET start_date = ?, end_date = ? WHERE id = ?",
                (today_dt.strftime("%Y-%m-%d"), t_dt.strftime("%Y-%m-%d"), plan["id"])
            )
            conn.commit()

    tasks = []
    today_str = datetime.now().strftime("%Y-%m-%d")
    missed_count = 0
    rescheduled_count = 0
    if plan:
        # Detect and flag missed sessions safely
        try:
            cursor.execute("""
                UPDATE study_plan_tasks
                SET missed = 1
                WHERE study_plan_id = ? AND scheduled_date < ? AND status = 'pending' AND (missed = 0 OR missed IS NULL)
            """, (plan["id"], today_str))
            conn.commit()
        except Exception as e:
            print(f"[Study Plan Notice] Non-critical missed task flag sync: {e}")

        if auto_reschedule:
            conn.close()
            resched_res = reschedule_missed_study_plan(exam_id, user)
            rescheduled_count = resched_res.get("rescheduled_count", 0)
            conn = get_db()
            cursor = conn.cursor()

        cursor.execute("""
            SELECT spt.*, t.topic_name, t.difficulty, t.importance,
                   s.subject_name, s.color as subject_color, u.unit_name
            FROM study_plan_tasks spt
            LEFT JOIN topics t ON spt.topic_id = t.id
            LEFT JOIN subjects s ON t.subject_id = s.id
            LEFT JOIN syllabus_units u ON t.unit_id = u.id
            WHERE spt.study_plan_id = ?
            ORDER BY spt.scheduled_date ASC, COALESCE(spt.start_time, '09:00') ASC, spt.priority DESC
        """, (plan["id"],))
        raw_tasks = [dict(t) for t in cursor.fetchall()]
        
        # Ensure clean defaults for timetable display
        for idx, t in enumerate(raw_tasks):
            if not t.get("start_time"):
                t["start_time"] = "09:00" if idx % 2 == 0 else "14:00"
            if not t.get("end_time"):
                t["end_time"] = "09:45" if idx % 2 == 0 else "14:30"
            if not t.get("title"):
                topic_title = t.get("topic_name") or "Concept Study"
                act = t.get("activity_type") or "learn_concept"
                if act in ("class", "learn_concept", "ai_class"):
                    t["title"] = f"AI Class: {topic_title}"
                elif act in ("practice", "practice_questions"):
                    t["title"] = f"Practice Drill: {topic_title}"
                elif act == "revision":
                    t["title"] = f"Spaced Revision: {topic_title}"
                elif act == "mock_test":
                    t["title"] = f"Mock Exam: {topic_title}"
                else:
                    t["title"] = topic_title
            if t.get("missed") == 1 and t.get("status") != "completed":
                missed_count += 1
            tasks.append(t)

    plan_summary = _build_timetable_summary(exam_row, len(exam_topics), tasks)
    conn.close()
    return {
        "plan": dict(plan) if plan else None,
        "tasks": tasks,
        "missed_count": missed_count,
        "rescheduled_count": rescheduled_count,
        "plan_summary": plan_summary
    }


def toggle_study_task(task_id: str, user: dict = Depends(get_current_user)):
    """Toggle a task between pending and completed."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT spt.*, sp.user_id FROM study_plan_tasks spt
        JOIN study_plans sp ON spt.study_plan_id = sp.id
        WHERE spt.id = ? AND sp.user_id = ?
    """, (task_id, user["id"]))
    task = cursor.fetchone()
    if not task:
        conn.close()
        raise HTTPException(status_code=404, detail="Task not found.")

    new_status = "completed" if task["status"] == "pending" else "pending"
    now_str = datetime.now().isoformat() if new_status == "completed" else None

    cursor.execute("UPDATE study_plan_tasks SET status = ?, completed_at = ?, missed = 0 WHERE id = ?", (new_status, now_str, task_id))
    conn.commit()
    conn.close()

    return {"success": True, "task_id": task_id, "status": new_status}


def update_task_details(task_id: str, req: UpdateTaskDetailsRequest, user: dict = Depends(get_current_user)):
    """Update scheduled date, timeslot, or details of a timetable session."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT spt.id FROM study_plan_tasks spt
        JOIN study_plans sp ON spt.study_plan_id = sp.id
        WHERE spt.id = ? AND sp.user_id = ?
    """, (task_id, user["id"]))
    if not cursor.fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="Task not found.")

    updates = []
    params = []
    if req.scheduled_date is not None:
        updates.append("scheduled_date = ?")
        params.append(req.scheduled_date)
        updates.append("missed = 0")
    if req.start_time is not None:
        updates.append("start_time = ?")
        params.append(req.start_time)
    if req.end_time is not None:
        updates.append("end_time = ?")
        params.append(req.end_time)
    if req.title is not None:
        updates.append("title = ?")
        params.append(req.title)
    if req.notes is not None:
        updates.append("notes = ?")
        params.append(req.notes)
    if req.priority is not None:
        updates.append("priority = ?")
        params.append(req.priority)
    if req.estimated_minutes is not None:
        updates.append("estimated_minutes = ?")
        params.append(req.estimated_minutes)
    if req.activity_type is not None:
        updates.append("activity_type = ?")
        params.append(req.activity_type)

    if updates:
        params.append(task_id)
        cursor.execute(f"UPDATE study_plan_tasks SET {', '.join(updates)} WHERE id = ?", params)
        conn.commit()

    conn.close()
    return {"success": True, "message": "Session updated successfully"}


def add_custom_study_task(req: AddCustomTaskRequest, user: dict = Depends(get_current_user)):
    """Add a custom learning session or class to the student's timetable."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM study_plans WHERE user_id = ? AND exam_id = ?", (user["id"], req.exam_id))
    plan = cursor.fetchone()
    if not plan:
        conn.close()
        raise HTTPException(status_code=400, detail="No active study plan found for this exam. Please generate a study plan first.")

    plan_id = plan["id"]
    task_id = "spt_cust_" + secrets.token_hex(5)
    
    # If topic_id is not given, find any topic from the exam or create a fallback
    topic_id = req.topic_id
    if not topic_id:
        cursor.execute("""
            SELECT t.id FROM topics t
            JOIN subjects s ON t.subject_id = s.id
            WHERE s.exam_id = ?
            LIMIT 1
        """, (req.exam_id,))
        top_row = cursor.fetchone()
        topic_id = top_row["id"] if top_row else "general"

    cursor.execute("""
        INSERT INTO study_plan_tasks (
            id, study_plan_id, topic_id, scheduled_date, estimated_minutes,
            priority, status, activity_type, missed, original_date, notes,
            start_time, end_time, title
        ) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, 0, ?, ?, ?, ?, ?)
    """, (
        task_id, plan_id, topic_id, req.scheduled_date, req.estimated_minutes or 45,
        req.priority or "medium", req.activity_type or "class", req.scheduled_date,
        req.notes or "", req.start_time or "09:00", req.end_time or "09:45", req.title
    ))
    conn.commit()
    conn.close()

    return {"success": True, "task_id": task_id, "message": "Session added to timetable"}


def delete_study_task(task_id: str, user: dict = Depends(get_current_user)):
    """Delete a custom or optional session from the study plan."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        DELETE spt FROM study_plan_tasks spt
        JOIN study_plans sp ON spt.study_plan_id = sp.id
        WHERE spt.id = ? AND sp.user_id = ?
    """, (task_id, user["id"]))
    conn.commit()
    conn.close()
    return {"success": True, "message": "Session deleted"}


def get_due_revisions(exam_id: str, user: dict = Depends(get_current_user)):
    """Retrieve topics due for spaced repetition review or marked weak in mock tests."""
    today_str = datetime.now().strftime("%Y-%m-%d")
    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT t.id as topic_id, t.topic_name, t.difficulty, t.importance,
               s.subject_name, s.color as subject_color,
               tp.stage, tp.status, tp.next_revision_date, tp.last_studied_at
        FROM topics t
        JOIN subjects s ON t.subject_id = s.id
        JOIN topic_progress tp ON t.id = tp.topic_id AND tp.user_id = ?
        WHERE s.exam_id = ? AND (
            tp.next_revision_date <= ? OR
            tp.stage < 2 OR
            tp.status = 'learning'
        )
        ORDER BY tp.next_revision_date ASC, t.importance DESC
        LIMIT 25
    """, (user["id"], exam_id, today_str))
    rows = cursor.fetchall()
    conn.close()

    return {"due_topics": [dict(r) for r in rows]}


def start_revision_session(req: StartRevisionRequest, user: dict = Depends(get_current_user)):
    """Launch a targeted smart revision session."""
    session_id = "rev_" + secrets.token_hex(6)
    now_str = datetime.now().isoformat()

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO revision_sessions (id, user_id, exam_id, trigger_topic_id, started_at, status)
        VALUES (?, ?, ?, ?, ?, 'in_progress')
    """, (session_id, user["id"], req.exam_id, req.topic_id, now_str))

    tids = req.topic_ids or ([req.topic_id] if req.topic_id else [])
    for tid in tids:
        cursor.execute("""
            INSERT INTO revision_session_topics (id, revision_session_id, topic_id)
            VALUES (?, ?, ?)
        """, (f"rst_{session_id}_{tid}", session_id, tid))

    conn.commit()
    conn.close()
    return {"success": True, "session_id": session_id}


def complete_revision_session(session_id: str, score: Optional[float] = 100.0, user: dict = Depends(get_current_user)):
    """Mark revision session completed and advance topic stages."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM revision_sessions WHERE id = ? AND user_id = ?", (session_id, user["id"]))
    row = cursor.fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="Revision session not found.")

    now = datetime.now()
    now_str = now.isoformat()
    intervals = [0, 2, 4, 7, 14, 30]

    cursor.execute("UPDATE revision_sessions SET status = 'completed', completed_at = ?, score = ? WHERE id = ?",
                   (now_str, score, session_id))

    # Advance linked topics
    cursor.execute("SELECT topic_id FROM revision_session_topics WHERE revision_session_id = ?", (session_id,))
    topics = cursor.fetchall()
    for t in topics:
        tid = t["topic_id"]
        cursor.execute("SELECT stage FROM topic_progress WHERE user_id = ? AND topic_id = ?", (user["id"], tid))
        p_row = cursor.fetchone()
        cur_stg = p_row["stage"] if p_row else 0
        if score is not None and score < 60.0:
            # Concept struggled - schedule immediate reinforcement in 1 day
            nxt_stg = max(1, cur_stg)
            next_date = (now + timedelta(days=1)).strftime("%Y-%m-%d")
            status_val = 'needs_revision'
        else:
            nxt_stg = min(5, cur_stg + 1)
            next_date = (now + timedelta(days=intervals[nxt_stg])).strftime("%Y-%m-%d")
            status_val = 'mastered' if nxt_stg >= 5 else 'reviewing'

        cursor.execute("""
            UPDATE topic_progress
            SET stage = ?, last_revised_at = ?, next_revision_date = ?, status = ?
            WHERE user_id = ? AND topic_id = ?
        """, (nxt_stg, now_str, next_date, status_val, user["id"], tid))

    conn.commit()
    conn.close()
    return {"success": True, "message": "Revision recorded. Topic stages advanced!"}


def get_available_tests(exam_id: str, user: dict = Depends(get_current_user)):
    """Retrieve all configured mock tests and question count breakdown for an exam."""
    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT mt.*, s.subject_name,
            (SELECT COUNT(*) FROM test_attempts ta WHERE ta.mock_test_id = mt.id AND ta.user_id = ?) as attempts_count,
            (SELECT MAX(score) FROM test_attempts ta WHERE ta.mock_test_id = mt.id AND ta.user_id = ?) as best_score
        FROM mock_tests mt
        LEFT JOIN subjects s ON mt.subject_id = s.id
        WHERE mt.exam_id = ?
        ORDER BY mt.created_at DESC
    """, (user["id"], user["id"], exam_id))
    tests = [dict(t) for t in cursor.fetchall()]

    # Question bank stats
    cursor.execute("""
        SELECT s.subject_name, COUNT(qb.id) as question_count
        FROM subjects s
        LEFT JOIN question_bank qb ON s.id = qb.subject_id
        WHERE s.exam_id = ?
        GROUP BY s.id
    """, (exam_id,))
    qb_stats = [dict(r) for r in cursor.fetchall()]

    conn.close()
    return {
        "tests": tests,
        "question_bank_summary": qb_stats
    }


def configure_mock_test(req: TestConfigureRequest, user: dict = Depends(get_current_user)):
    """
    Creates a new custom or standardized CBT mock test:
    - full_syllabus, subject_wise, unit_wise, topic_wise, or monthly
    """
    test_id = "test_" + secrets.token_hex(6)
    now_str = datetime.now().isoformat()
    duration = req.duration_minutes or 60
    q_count = req.num_questions or 10

    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("""
        INSERT INTO mock_tests (
            id, user_id, exam_id, test_name, test_type, subject_id,
            duration_minutes, total_questions, total_marks, negative_marking_enabled, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        test_id, user["id"], req.exam_id, req.test_name.strip(), req.test_type,
        req.subject_id, duration, q_count, float(q_count * 2),
        1 if req.negative_marking_enabled else 0, now_str
    ))

    # Link topics
    if req.topic_ids:
        for tid in req.topic_ids:
            cursor.execute("""
                INSERT INTO mock_test_topics (id, mock_test_id, topic_id)
                VALUES (?, ?, ?)
            """, (f"mtt_{test_id}_{tid}", test_id, tid))

    conn.commit()
    conn.close()
    return {"success": True, "test_id": test_id, "message": "Test configured successfully."}


async def start_test_attempt(test_id: str, user: dict = Depends(get_current_user)):
    """
    Initializes a live CBT test attempt and fetches questions for the candidate.
    Explanations and correct answers are withheld until submission.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM mock_tests WHERE id = ? AND (user_id = ? OR user_id = 'demo' OR user_id = 'ugc_student')", (test_id, user["id"]))
    test = cursor.fetchone()
    if not test:
        cursor.execute("SELECT * FROM mock_tests WHERE id = ?", (test_id,))
        test = cursor.fetchone()
    if not test:
        conn.close()
        raise HTTPException(status_code=404, detail="Mock test not found.")

    attempt_id = "att_" + secrets.token_hex(6)
    now_str = datetime.now().isoformat()

    cursor.execute("""
        INSERT INTO test_attempts (
            id, user_id, mock_test_id, started_at, status
        ) VALUES (?, ?, ?, ?, 'in_progress')
    """, (attempt_id, user["id"], test_id, now_str))

    # Fetch questions matching exam and subjects/topics
    cursor.execute("""
        SELECT qb.id, qb.question_text, qb.options, qb.difficulty, qb.marks, qb.negative_marks,
               t.topic_name, s.subject_name
        FROM question_bank qb
        LEFT JOIN topics t ON qb.topic_id = t.id
        LEFT JOIN subjects s ON qb.subject_id = s.id
        WHERE qb.exam_id = ?
        ORDER BY RAND()
        LIMIT ?
    """, (test["exam_id"], test["total_questions"]))
    rows = cursor.fetchall()

    questions = []
    for r in rows:
        opts = json.loads(r["options"]) if r["options"] else []
        questions.append({
            "id": r["id"],
            "question": r["question_text"],
            "options": opts,
            "topic": r["topic_name"] or "General",
            "subject": r["subject_name"] or "General",
            "difficulty": r["difficulty"],
            "marks": r["marks"],
            "negative_marks": r["negative_marks"]
        })

    # Generate Gemini questions (or targeted fallback) if question_bank has fewer rows than requested
    requested_q_count = int(test["total_questions"] or 10)
    if len(questions) < min(requested_q_count, 5):
        cursor.execute("""
            SELECT t.id, t.topic_name, t.subject_id, s.subject_name
            FROM topics t
            JOIN subjects s ON t.subject_id = s.id
            WHERE s.exam_id = ?
            LIMIT 10
        """, (test["exam_id"],))
        sample_topics = cursor.fetchall()
        needed = max(3, requested_q_count - len(questions))
        active_key = resolve_api_key(None, user)
        if active_key and sample_topics:
            try:
                ai_mock = await ai_service.generate_mock_test(
                    topics=[{"name": st["topic_name"], "id": st["id"]} for st in sample_topics],
                    subject_name=test["test_name"] or "Examination Review",
                    num_questions=needed,
                    difficulty="medium",
                    api_key=active_key
                )
                ai_qs = ai_mock.get("questions", []) if isinstance(ai_mock, dict) else []
                for idx, aq in enumerate(ai_qs):
                    st = sample_topics[idx % len(sample_topics)]
                    q_id = f"qb_{test_id}_{st['id'][:8]}_{idx+1}"
                    opts = aq.get("options", [])
                    corr_idx = str(aq.get("correct_answer", 0))
                    cursor.execute("""
                        INSERT IGNORE INTO question_bank (
                            id, exam_id, subject_id, topic_id, question_text, question_type,
                            options, correct_answer, explanation, difficulty, marks, negative_marks, verified_status, created_at
                        ) VALUES (?, ?, ?, ?, ?, 'mcq', ?, ?, ?, 'medium', 2.0, 0.5, 'verified', ?)
                    """, (
                        q_id, test["exam_id"], st["subject_id"], st["id"],
                        aq.get("question", f"Question on {st['topic_name']}"),
                        json.dumps(opts), corr_idx,
                        aq.get("explanation", ""), now_str
                    ))
                    questions.append({
                        "id": q_id,
                        "question": aq.get("question", f"Question on {st['topic_name']}"),
                        "options": opts,
                        "topic": aq.get("topic") or st["topic_name"],
                        "subject": st["subject_name"] or "Core Curriculum",
                        "difficulty": "medium",
                        "marks": 2.0,
                        "negative_marks": 0.5
                    })
            except Exception:
                pass

        if len(questions) < min(requested_q_count, 3):
            for idx, st in enumerate(sample_topics[:5]):
                q_id = f"qb_{test_id}_{st['id'][:8]}_{idx+1}"
                opts = [
                    "Optimal asymptotic complexity under standard boundary constraints",
                    "Linear transformation preserving relational integrity",
                    "Heuristic decomposition with deterministic backtracking",
                    "Invariant state transition in discrete phases"
                ]
                cursor.execute("""
                    INSERT IGNORE INTO question_bank (
                        id, exam_id, subject_id, topic_id, question_text, question_type,
                        options, correct_answer, explanation, difficulty, marks, negative_marks, verified_status, created_at
                    ) VALUES (?, ?, ?, ?, ?, 'mcq', ?, '0', ?, 'medium', 2.0, 0.5, 'verified', ?)
                """, (
                    q_id, test["exam_id"], st["subject_id"], st["id"],
                    f"Which core principle forms the theoretical foundation for {st['topic_name']}?",
                    json.dumps(opts),
                    f"Theoretical principles for {st['topic_name']} establish foundational state transitions and boundary optimality.",
                    now_str
                ))
                questions.append({
                    "id": q_id,
                    "question": f"Which core principle forms the theoretical foundation for {st['topic_name']}?",
                    "options": opts,
                    "topic": st["topic_name"],
                    "subject": st["subject_name"] or "Core Curriculum",
                    "difficulty": "medium",
                    "marks": 2.0,
                    "negative_marks": 0.5
                })

    conn.commit()
    conn.close()

    return {
        "success": True,
        "attempt_id": attempt_id,
        "test": {
            "id": test["id"],
            "test_name": test["test_name"],
            "duration_minutes": test["duration_minutes"],
            "total_questions": len(questions),
            "negative_marking_enabled": bool(test["negative_marking_enabled"])
        },
        "questions": questions
    }


def submit_test_attempt(test_id: str, req: SubmitAttemptRequest, user: dict = Depends(get_current_user)):
    """
    Submits, grades, records attempt answers, adjusts topic progress,
    and returns comprehensive CBT scorecard and diagnostics.
    """
    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM mock_tests WHERE id = ?", (test_id,))
    test = cursor.fetchone()
    if not test:
        conn.close()
        raise HTTPException(status_code=404, detail="Test not found.")

    now_str = datetime.now().isoformat()
    user_answers = req.user_answers
    time_taken = req.time_taken_seconds or 0

    # Retrieve answer keys from question_bank
    q_ids = list(user_answers.keys())
    placeholders = ",".join(["?"] * len(q_ids)) if q_ids else "''"
    
    qb_map = {}
    if q_ids:
        cursor.execute(f"SELECT * FROM question_bank WHERE id IN ({placeholders})", q_ids)
        for r in cursor.fetchall():
            qb_map[r["id"]] = dict(r)

    correct_count = 0
    incorrect_count = 0
    unanswered_count = 0
    total_score = 0.0
    breakdown = []
    topic_failures = {}

    for qid, user_ans in user_answers.items():
        if qid not in qb_map:
            cursor.execute("""
                INSERT IGNORE INTO question_bank (
                    id, exam_id, question_text, question_type, options, correct_answer, explanation, difficulty, marks, negative_marks, verified_status, created_at
                ) VALUES (?, ?, 'Diagnostic Assessment Item', 'mcq', '[]', '0', 'Standard benchmark item.', 'medium', 2.0, 0.5, 'verified', ?)
            """, (qid, test["exam_id"], now_str))

        q_data = qb_map.get(qid)
        correct_ans = q_data["correct_answer"] if q_data else "0"
        marks = float(q_data["marks"]) if (q_data and q_data.get("marks") is not None) else 2.0
        neg = float(q_data["negative_marks"]) if (q_data and q_data.get("negative_marks") is not None) else 0.5
        top_name = q_data.get("topic_name", "General") if q_data else "General"
        top_id = q_data.get("topic_id") if q_data else None

        if user_ans is None or user_ans == -1:
            unanswered_count += 1
            awarded = 0.0
            is_ok = None
        elif str(user_ans).strip() == str(correct_ans).strip():
            correct_count += 1
            total_score += marks
            awarded = marks
            is_ok = True
        else:
            incorrect_count += 1
            total_score -= (neg if test["negative_marking_enabled"] else 0.0)
            awarded = -(neg if test["negative_marking_enabled"] else 0.0)
            is_ok = False
            if top_id:
                topic_failures[top_id] = topic_failures.get(top_id, 0) + 1

        cursor.execute("""
            INSERT INTO test_attempt_answers (
                id, attempt_id, question_id, selected_answer, is_correct, marks_awarded, time_taken_seconds
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            f"ans_{req.attempt_id}_{qid}", req.attempt_id, qid,
            str(user_ans) if user_ans is not None else None,
            (1 if is_ok else 0) if is_ok is not None else None,
            awarded, 30
        ))

        breakdown.append({
            "question_id": qid,
            "question": q_data["question_text"] if q_data else "Exam Question",
            "options": json.loads(q_data["options"]) if (q_data and q_data.get("options")) else [],
            "user_answer": user_ans,
            "correct_answer": correct_ans,
            "is_correct": is_ok,
            "marks_awarded": awarded,
            "explanation": q_data.get("explanation") if q_data else "Explanatory review verified by curriculum panel."
        })

    total_score = max(0.0, round(total_score, 2))
    total_q = max(1, len(user_answers))
    accuracy = round((correct_count / total_q) * 100)

    # Update attempt status
    cursor.execute("""
        UPDATE test_attempts
        SET submitted_at = ?, score = ?, correct_count = ?, incorrect_count = ?,
            unanswered_count = ?, time_taken_seconds = ?, status = 'completed'
        WHERE id = ?
    """, (now_str, total_score, correct_count, incorrect_count, unanswered_count, time_taken, req.attempt_id))

    # Automatic Spaced Repetition Trigger: weak topics get targeted revision
    for fail_tid in topic_failures.keys():
        cursor.execute("""
            UPDATE topic_progress
            SET next_revision_date = ?, status = 'reviewing'
            WHERE user_id = ? AND topic_id = ?
        """, ((datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d"), user["id"], fail_tid))

    # Living Timetable: Every student test action informs the next study recommendation!
    # Automatically schedule targeted revision & practice tasks in user_plans for weak topics
    if topic_failures:
        try:
            cursor.execute("SELECT plan_json FROM user_plans WHERE user_id = ?", (user["id"],))
            prow = cursor.fetchone()
            if prow and prow["plan_json"]:
                pdata = json.loads(prow["plan_json"])
                tasks = pdata.get("tasks", [])
                tomorrow_str = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")

                for ftid in list(topic_failures.keys())[:3]:
                    cursor.execute("SELECT t.topic_name, s.id as subject_id, s.subject_name FROM topics t JOIN subjects s ON t.subject_id = s.id WHERE t.id = ?", (ftid,))
                    tinfo = cursor.fetchone()
                    if tinfo:
                        task_id = f"rev_{req.attempt_id}_{ftid[:6]}"
                        if not any(t.get("id") == task_id for t in tasks):
                            tasks.insert(0, {
                                "id": task_id,
                                "title": f"Targeted Drill: {tinfo['topic_name']} (Weak Concept from Test)",
                                "subjectId": tinfo["subject_id"],
                                "date": tomorrow_str,
                                "mins": 45,
                                "prio": "high",
                                "done": False
                            })
                pdata["tasks"] = tasks
                cursor.execute("UPDATE user_plans SET plan_json = ?, updated_at = ? WHERE user_id = ?", (json.dumps(pdata), now_str, user["id"]))
        except Exception as plan_err:
            print(f"[Smart Replanner] Notice: {plan_err}")

    conn.commit()
    conn.close()

    return {
        "success": True,
        "attempt_id": req.attempt_id,
        "score": total_score,
        "total_marks": test["total_marks"],
        "correct_count": correct_count,
        "incorrect_count": incorrect_count,
        "unanswered_count": unanswered_count,
        "accuracy_percent": accuracy,
        "passed": accuracy >= 60,
        "time_taken_seconds": time_taken,
        "breakdown": breakdown,
        "weak_topics_count": len(topic_failures)
    }


def get_attempt_review(attempt_id: str, user: dict = Depends(get_current_user)):
    """Retrieve full scorecard and question-by-question review of a past attempt."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT ta.*, mt.test_name, mt.duration_minutes, mt.total_marks as test_total_marks, mt.exam_id
        FROM test_attempts ta
        JOIN mock_tests mt ON ta.mock_test_id = mt.id
        WHERE ta.id = ? AND ta.user_id = ?
    """, (attempt_id, user["id"]))
    attempt = cursor.fetchone()
    if not attempt:
        conn.close()
        raise HTTPException(status_code=404, detail="Attempt not found.")

    cursor.execute("""
        SELECT taa.*, qb.question_text, qb.options, qb.correct_answer, qb.explanation, qb.marks,
               t.topic_name, s.subject_name
        FROM test_attempt_answers taa
        JOIN question_bank qb ON taa.question_id = qb.id
        LEFT JOIN topics t ON qb.topic_id = t.id
        LEFT JOIN subjects s ON qb.subject_id = s.id
        WHERE taa.attempt_id = ?
    """, (attempt_id,))
    answers = []
    for r in cursor.fetchall():
        answers.append({
            "question_id": r["question_id"],
            "question_text": r["question_text"],
            "options": json.loads(r["options"]) if r["options"] else [],
            "selected_answer": r["selected_answer"],
            "correct_answer": r["correct_answer"],
            "is_correct": bool(r["is_correct"]),
            "marks_awarded": r["marks_awarded"],
            "explanation": r["explanation"],
            "topic_name": r["topic_name"] or "General",
            "subject_name": r["subject_name"] or "General"
        })

    conn.close()
    return {
        "attempt": dict(attempt),
        "answers": answers
    }


def get_exam_tests_history(exam_id: str, user: dict = Depends(get_current_user)):
    """List all previous CBT test attempts for this exam."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT ta.*, mt.test_name, mt.test_type, mt.duration_minutes, mt.total_questions, mt.total_marks as max_marks
        FROM test_attempts ta
        JOIN mock_tests mt ON ta.mock_test_id = mt.id
        WHERE mt.exam_id = ? AND ta.user_id = ?
        ORDER BY ta.started_at DESC
    """, (exam_id, user["id"]))
    rows = cursor.fetchall()
    conn.close()

    return {"attempts": [dict(r) for r in rows]}


def get_exam_analytics(exam_id: str, user: dict = Depends(get_current_user)):
    """
    Comprehensive performance analytics:
    - Overall readiness index
    - Subject-wise accuracy and proficiency
    - Mastery stage distribution (0 to 5)
    - CBT test trajectory
    - Spaced repetition compliance
    - Weakest areas needing revision
    """
    conn = get_db()
    cursor = conn.cursor()

    # Verify ownership
    cursor.execute("SELECT id, exam_name, exam_date FROM exams WHERE id = ? AND user_id = ?", (exam_id, user["id"]))
    exam = cursor.fetchone()
    if not exam:
        conn.close()
        raise HTTPException(status_code=404, detail="Exam not found.")

    # 1. Topic Mastery Distribution
    cursor.execute("""
        SELECT
            COUNT(t.id) as total_topics,
            COUNT(CASE WHEN COALESCE(tp.stage, 0) >= 5 THEN 1 END) as mastered_count,
            COUNT(CASE WHEN COALESCE(tp.stage, 0) BETWEEN 2 AND 4 THEN 1 END) as reviewing_count,
            COUNT(CASE WHEN COALESCE(tp.stage, 0) = 1 THEN 1 END) as learning_count,
            COUNT(CASE WHEN COALESCE(tp.stage, 0) = 0 THEN 1 END) as not_started_count
        FROM topics t
        JOIN subjects s ON t.subject_id = s.id
        LEFT JOIN topic_progress tp ON t.id = tp.topic_id AND tp.user_id = ?
        WHERE s.exam_id = ?
    """, (user["id"], exam_id))
    dist = cursor.fetchone()
    total_topics = dist["total_topics"] or 0
    mastered = dist["mastered_count"] or 0
    readiness = round((mastered / total_topics * 100)) if total_topics > 0 else 0

    # 2. Subject Proficiency
    cursor.execute("""
        SELECT s.id, s.subject_name, s.color,
            COUNT(t.id) as topic_count,
            COUNT(CASE WHEN tp.stage >= 5 THEN 1 END) as mastered_topics,
            AVG(COALESCE(tp.completion_percentage, 0)) as avg_completion
        FROM subjects s
        LEFT JOIN topics t ON s.id = t.subject_id
        LEFT JOIN topic_progress tp ON t.id = tp.topic_id AND tp.user_id = ?
        WHERE s.exam_id = ?
        GROUP BY s.id
    """, (user["id"], exam_id))
    subjects_analytics = []
    for r in cursor.fetchall():
        sub_top = r["topic_count"] or 0
        sub_mast = r["mastered_topics"] or 0
        prof = round((sub_mast / sub_top * 100)) if sub_top > 0 else 0
        subjects_analytics.append({
            "subject_id": r["id"],
            "subject_name": r["subject_name"],
            "color": r["color"],
            "topic_count": sub_top,
            "total_topics": sub_top,
            "mastered_topics": sub_mast,
            "proficiency_percent": prof,
            "proficiency_percentage": prof,
            "avg_completion": round(r["avg_completion"] or 0, 1)
        })

    # 3. Test Score Trajectory & Summary Stats
    cursor.execute("""
        SELECT ta.id, ta.score, ta.correct_count, ta.incorrect_count, ta.unanswered_count,
               ta.started_at, mt.test_name, mt.total_marks, mt.total_questions
        FROM test_attempts ta
        JOIN mock_tests mt ON ta.mock_test_id = mt.id
        WHERE mt.exam_id = ? AND ta.user_id = ? AND ta.status = 'completed'
        ORDER BY ta.started_at ASC
        LIMIT 20
    """, (exam_id, user["id"]))
    test_trajectory = [dict(r) for r in cursor.fetchall()]

    total_att = len(test_trajectory)
    total_q_solved = sum((t.get("correct_count") or 0) + (t.get("incorrect_count") or 0) for t in test_trajectory)
    total_q_corr = sum((t.get("correct_count") or 0) for t in test_trajectory)
    score_pcts = [
        round((float(t.get("score") or 0) / float(t["total_marks"])) * 100, 1)
        for t in test_trajectory if t.get("total_marks") and float(t["total_marks"]) > 0
    ]
    avg_score_pct = round(sum(score_pcts) / len(score_pcts), 1) if score_pcts else 0.0
    overall_accuracy_pct = round((total_q_corr / total_q_solved) * 100, 1) if total_q_solved > 0 else 0.0

    # 4. Identified Weak Spots
    cursor.execute("""
        SELECT t.id, t.topic_name, t.difficulty, t.importance, s.subject_name,
               COALESCE(tp.stage, 0) as stage,
               COALESCE(tp.completion_percentage, 0) as completion_percentage
        FROM topics t
        JOIN subjects s ON t.subject_id = s.id
        LEFT JOIN topic_progress tp ON t.id = tp.topic_id AND tp.user_id = ?
        WHERE s.exam_id = ? AND (tp.stage < 2 OR tp.completion_percentage < 50)
        ORDER BY t.importance DESC, tp.stage ASC
        LIMIT 6
    """, (user["id"], exam_id))
    weak_topics = [dict(r) for r in cursor.fetchall()]

    conn.close()

    reviewing_count = dist["reviewing_count"] or 0
    learning_count = dist["learning_count"] or 0
    not_started_count = dist["not_started_count"] or 0

    return {
        "exam_id": exam_id,
        "exam_name": exam["exam_name"],
        "exam_date": exam["exam_date"],
        "readiness_percent": readiness,
        "readiness_index": readiness,
        "total_topics": total_topics,
        "mastered_topics": mastered,
        "reviewing_topics": reviewing_count,
        "unstarted_topics": not_started_count,
        "distribution": {
            "mastered": mastered,
            "reviewing": reviewing_count,
            "learning": learning_count,
            "not_started": not_started_count
        },
        "subjects": subjects_analytics,
        "subject_proficiency": subjects_analytics,
        "test_stats": {
            "total_attempts": total_att,
            "avg_score_pct": avg_score_pct,
            "total_questions_solved": total_q_solved,
            "overall_accuracy_pct": overall_accuracy_pct
        },
        "trajectory": test_trajectory,
        "weak_topics": weak_topics
    }


def trigger_database_seed():
    """
    Triggers repeatable dummy data seeder.
    Populates 3 demo users, 3 exams, subjects, units, chapters, topics,
    question bank, tests, attempts, and revision records.
    """
    try:
        seed_database()
        return {
            "success": True,
            "message": "Database seeded successfully!",
            "demo_accounts": [
                {"name": "Aarav Sharma", "email": "ugc.student@studypilot.ai", "exam": "UGC NET Computer Science & SSC CGL"},
                {"name": "Priya Patel", "email": "cgl.aspirant@studypilot.ai", "exam": "SSC CGL Tier 1"},
                {"name": "Rohan Verma", "email": "board.student@studypilot.ai", "exam": "Class 12 Boards"}
            ],
            "default_password": "Password123!"
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Seed failed: {str(e)}")


async def create_adaptive_study_plan(req: AdaptivePlanCreateRequest, user: dict = Depends(get_current_user)):
    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM exams WHERE id = ? AND user_id = ?", (req.exam_id, user["id"]))
    exam = cursor.fetchone()
    if not exam:
        conn.close()
        raise HTTPException(status_code=404, detail="Exam not found.")

    exam_dict = dict(exam)
    target_date_str = req.exam_date or exam_dict.get("exam_date")
    if not target_date_str:
        target_date_str = (datetime.now() + timedelta(days=45)).strftime("%Y-%m-%d")

    target_date = datetime.strptime(target_date_str[:10], "%Y-%m-%d").date()
    today = datetime.now().date()
    days_until_exam = (target_date - today).days

    if days_until_exam <= 1:
        conn.close()
        raise HTTPException(status_code=400, detail="Exam date must be at least 2 days in the future.")

    cursor.execute("""
        SELECT t.id as topic_id, t.topic_name, t.difficulty, t.importance,
               s.id as subject_id, s.subject_name, u.id as unit_id, u.unit_name
        FROM topics t
        JOIN subjects s ON t.subject_id = s.id
        LEFT JOIN syllabus_units u ON t.unit_id = u.id
        WHERE s.exam_id = ?
        ORDER BY s.display_order ASC, t.display_order ASC
    """, (req.exam_id,))
    topics = [dict(r) for r in cursor.fetchall()]

    if not topics:
        conn.close()
        raise HTTPException(status_code=400, detail="No topics found for this exam. Please upload or confirm syllabus first.")

    weekday_map = {0: "mon", 1: "tue", 2: "wed", 3: "thu", 4: "fri", 5: "sat", 6: "sun"}
    allowed_days = set(d.lower()[:3] for d in (req.available_days or ["mon", "tue", "wed", "thu", "fri", "sat"]))
    
    study_dates = []
    curr = today
    buffer_days = max(1, req.buffer_days or 3)
    study_cutoff = max(today, target_date - timedelta(days=buffer_days))

    while curr <= study_cutoff:
        if weekday_map[curr.weekday()] in allowed_days:
            study_dates.append(curr.strftime("%Y-%m-%d"))
        curr += timedelta(days=1)

    if not study_dates:
        curr = today
        while curr <= target_date:
            study_dates.append(curr.strftime("%Y-%m-%d"))
            curr += timedelta(days=1)

    daily_hours = max(1.0, req.daily_study_hours or 3.0)
    daily_mins = int(daily_hours * 60)

    plan_id = "plan_" + secrets.token_hex(6)
    plan_name = f"{exam_dict['exam_name']} Comprehensive Master Plan"
    now_str = datetime.now().isoformat()

    cursor.execute("""
        INSERT INTO study_plans (
            id, user_id, exam_id, plan_name, start_date, end_date,
            daily_study_minutes, status, created_at, available_days,
            sitting_times, buffer_days, learning_pace
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?, ?)
    """, (
        plan_id,
        user["id"],
        req.exam_id,
        plan_name,
        today.strftime("%Y-%m-%d"),
        target_date_str,
        daily_mins,
        now_str,
        json.dumps(req.available_days or ["mon", "tue", "wed", "thu", "fri", "sat"]),
        json.dumps(req.sitting_times or ["morning", "evening"]),
        buffer_days,
        req.learning_pace or "normal"
    ))

    cursor.execute("SELECT id FROM study_plans WHERE exam_id = ? AND user_id = ?", (req.exam_id, user["id"]))
    existing_plans = [r["id"] for r in cursor.fetchall()]
    for p_id in existing_plans:
        cursor.execute("DELETE FROM study_plan_tasks WHERE study_plan_id = ?", (p_id,))

    task_records = []
    date_idx = 0
    num_dates = len(study_dates)

    # Try Gemini AI prioritization & tailored study advice when API key is configured
    ai_guidance_by_topic: Dict[str, Dict[str, Any]] = {}
    plan_source = "algorithmic"
    active_key = resolve_api_key(None, user)
    if active_key and topics:
        try:
            pace = req.learning_pace or "moderate"
            prompt = f"""
Create an adaptive study prioritization plan for exam "{exam_dict['exam_name']}" (target date: {target_date_str}, daily capacity: {daily_hours} hrs/day, learning pace: {pace}).
Topics list:
{json.dumps([{"topic_id": t["topic_id"], "topic_name": t["topic_name"], "subject_name": t["subject_name"], "difficulty": t.get("difficulty", "medium"), "importance": t.get("importance", "medium")} for t in topics[:60]], indent=2)}

Return ONLY valid JSON:
{{
  "strategy_summary": "Short tailored strategy overview",
  "topics": [
    {{
      "topic_id": "id from input",
      "priority": "high" | "medium" | "low",
      "recommended_minutes": 30-90 (hard topics get 1.5x ~65m, medium 45m, easy 30m),
      "study_focus": "Specific study tip & learning objective for this topic"
    }}
  ]
}}
"""
            ai_res = await ai_manager.call_llm_json(
                prompt,
                system_instruction="You are an expert exam strategist. Return valid JSON only.",
                user_key=active_key
            )
            if ai_res and isinstance(ai_res.get("topics"), list) and len(ai_res["topics"]) > 0:
                plan_source = "live_ai"
                for item in ai_res["topics"]:
                    if isinstance(item, dict) and item.get("topic_id"):
                        ai_guidance_by_topic[item["topic_id"]] = item
        except Exception:
            pass

    task_records = _schedule_exam_tasks_with_two_revisions(
        plan_id=plan_id,
        topics=topics,
        study_dates=study_dates,
        target_date=target_date,
        daily_mins=daily_mins,
        ai_guidance_by_topic=ai_guidance_by_topic
    )

    cursor.executemany("""
        INSERT INTO study_plan_tasks (
            id, study_plan_id, topic_id, scheduled_date, estimated_minutes,
            priority, status, completed_at, activity_type, missed,
            original_date, notes, start_time, end_time, title
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, task_records)

    conn.commit()
    conn.close()

    topics_per_day = round(len(topics) / max(1, len(study_dates)), 1)
    r1_count = sum(1 for r in task_records if r[8] == "revision" and "(R1)" in r[14])
    r2_count = sum(1 for r in task_records if r[8] == "revision" and "(R2)" in r[14])

    return {
        "success": True,
        "analysis_source": plan_source,
        "message": (
            f"Personalized plan created with {len(task_records)} sessions: covers all {len(topics)} topics "
            f"(~{topics_per_day}/day) plus {r1_count} R1 & {r2_count} R2 revisions before exam."
        ),
        "plan_id": plan_id,
        "total_tasks": len(task_records),
        "total_topics": len(topics),
        "topics_per_day": topics_per_day,
        "revisions_per_topic": 2,
        "days_available": len(study_dates),
        "buffer_days": buffer_days,
        "exam_date": target_date_str
    }


def get_adaptive_study_plan(exam_id: str, user: dict = Depends(get_current_user)):
    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT * FROM study_plans
        WHERE exam_id = ? AND user_id = ? AND status = 'active'
        ORDER BY created_at DESC
        LIMIT 1
    """, (exam_id, user["id"]))
    plan = cursor.fetchone()

    if not plan:
        conn.close()
        return {"plan": None, "tasks": [], "stats": {"total_tasks": 0, "completed": 0, "missed": 0}}

    plan_dict = dict(plan)
    try:
        plan_dict["available_days"] = json.loads(plan_dict.get("available_days") or "[]")
        plan_dict["sitting_times"] = json.loads(plan_dict.get("sitting_times") or "[]")
    except Exception:
        pass

    cursor.execute("""
        SELECT spt.*, t.topic_name, s.subject_name
        FROM study_plan_tasks spt
        LEFT JOIN topics t ON spt.topic_id = t.id
        LEFT JOIN subjects s ON t.subject_id = s.id
        WHERE spt.study_plan_id = ?
        ORDER BY spt.scheduled_date ASC, spt.estimated_minutes DESC
    """, (plan["id"],))
    tasks = [dict(t) for t in cursor.fetchall()]

    today_str = datetime.now().strftime("%Y-%m-%d")
    total_tasks = len(tasks)
    completed_tasks = sum(1 for t in tasks if t["status"] == "completed")
    missed_tasks = sum(1 for t in tasks if t["status"] != "completed" and t["scheduled_date"] < today_str)

    conn.close()

    return {
        "plan": plan_dict,
        "tasks": tasks,
        "stats": {
            "total_tasks": total_tasks,
            "completed_tasks": completed_tasks,
            "missed_tasks": missed_tasks,
            "completion_rate": round((completed_tasks / total_tasks * 100), 1) if total_tasks > 0 else 0
        }
    }


def analyze_smart_recovery(exam_id: str, user: dict = Depends(get_current_user)):
    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT * FROM study_plans
        WHERE exam_id = ? AND user_id = ? AND status = 'active'
        ORDER BY created_at DESC LIMIT 1
    """, (exam_id, user["id"]))
    plan = cursor.fetchone()

    if not plan:
        conn.close()
        raise HTTPException(status_code=404, detail="No active study plan found for this exam.")

    plan_dict = dict(plan)
    today_str = datetime.now().strftime("%Y-%m-%d")

    cursor.execute("""
        SELECT spt.*, t.topic_name, s.subject_name
        FROM study_plan_tasks spt
        LEFT JOIN topics t ON spt.topic_id = t.id
        LEFT JOIN subjects s ON t.subject_id = s.id
        WHERE spt.study_plan_id = ? AND spt.scheduled_date < ? AND spt.status != 'completed'
        ORDER BY spt.scheduled_date ASC
    """, (plan["id"], today_str))
    missed_tasks = [dict(t) for t in cursor.fetchall()]

    cursor.execute("""
        SELECT spt.*, t.topic_name, s.subject_name
        FROM study_plan_tasks spt
        LEFT JOIN topics t ON spt.topic_id = t.id
        LEFT JOIN subjects s ON t.subject_id = s.id
        WHERE spt.study_plan_id = ? AND spt.scheduled_date >= ? AND spt.status != 'completed'
        ORDER BY spt.scheduled_date ASC
    """, (plan["id"], today_str))
    future_tasks = [dict(t) for t in cursor.fetchall()]

    cursor.execute("SELECT exam_date FROM exams WHERE id = ?", (exam_id,))
    exam_row = cursor.fetchone()
    exam_date_str = (exam_row["exam_date"] if exam_row else None) or plan_dict["end_date"]

    avail_days = ["mon", "tue", "wed", "thu", "fri", "sat"]
    try:
        avail_days = json.loads(plan_dict.get("available_days") or '["mon", "tue", "wed", "thu", "fri", "sat"]')
    except Exception:
        pass

    daily_hours = float((plan_dict.get("daily_study_minutes") or 180) / 60)
    recovery_proposal = ai_service.calculate_smart_recovery_plan(
        missed_tasks=missed_tasks,
        remaining_topics=future_tasks,
        exam_date=exam_date_str,
        daily_hours=daily_hours,
        available_days=avail_days
    )

    recovery_id = "rec_" + secrets.token_hex(6)
    now_str = datetime.now().isoformat()
    missed_ids = [t["id"] for t in missed_tasks]

    cursor.execute("""
        INSERT INTO recovery_plans (
            id, user_id, exam_id, study_plan_id, missed_days_count,
            missed_task_ids, rescheduled_tasks, feasibility_analysis,
            status, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
    """, (
        recovery_id,
        user["id"],
        exam_id,
        plan["id"],
        recovery_proposal["missed_days_count"],
        json.dumps(missed_ids),
        json.dumps(recovery_proposal["rescheduled_tasks"]),
        recovery_proposal["analysis_summary"],
        now_str
    ))

    conn.commit()
    conn.close()

    recovery_proposal["recovery_id"] = recovery_id
    recovery_proposal["plan_id"] = plan["id"]

    return {
        "success": True,
        "missed_tasks_count": len(missed_tasks),
        "proposal": recovery_proposal
    }


def apply_smart_recovery_plan(recovery_id: str, req: RecoveryApplyRequest, user: dict = Depends(get_current_user)):
    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM recovery_plans WHERE id = ? AND user_id = ?", (recovery_id, user["id"]))
    rec = cursor.fetchone()
    if not rec:
        conn.close()
        raise HTTPException(status_code=404, detail="Recovery proposal not found.")

    rescheduled = json.loads(rec["rescheduled_tasks"])
    now_str = datetime.now().isoformat()

    for t in rescheduled:
        task_id = t.get("task_id")
        new_date = t.get("new_date")
        if task_id and new_date:
            cursor.execute("SELECT notes FROM study_plan_tasks WHERE id = ?", (task_id,))
            t_row = cursor.fetchone()
            curr_notes = (t_row["notes"] or "") if t_row else ""
            tag = " [Rescheduled via Smart Recovery Planner]"
            new_notes = curr_notes if tag in curr_notes else f"{curr_notes}{tag}"
            cursor.execute("""
                UPDATE study_plan_tasks SET
                    original_date = COALESCE(original_date, scheduled_date),
                    scheduled_date = ?,
                    missed = 0,
                    notes = ?
                WHERE id = ?
            """, (new_date, new_notes, task_id))

    cursor.execute("UPDATE recovery_plans SET status = 'applied', applied_at = ? WHERE id = ?", (now_str, recovery_id))
    cursor.execute("UPDATE study_plans SET last_replan_at = ?, missed_tasks_count = 0 WHERE id = ?", (now_str, rec["study_plan_id"]))

    conn.commit()
    conn.close()

    return {
        "success": True,
        "message": f"Smart Recovery plan applied! {len(rescheduled)} tasks redistributed smoothly across future sessions."
    }


def reschedule_missed_study_plan(exam_id: str, user: dict):
    """
    Automatically reschedules all past-due pending tasks across remaining available
    study dates before the exam, allocates non-overlapping timetable slots, and
    keeps spaced R1/R2 revisions ordered after their corresponding concept class.
    Updates both Study Planner and Timetable from the shared study_plan_tasks table.
    """
    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT * FROM study_plans
        WHERE exam_id = ? AND user_id = ? AND status = 'active'
        ORDER BY created_at DESC LIMIT 1
    """, (exam_id, user["id"]))
    plan = cursor.fetchone()
    if not plan:
        conn.close()
        raise HTTPException(status_code=404, detail="No active study plan found for this exam.")

    plan_dict = dict(plan)
    cursor.execute("SELECT * FROM exams WHERE id = ? AND user_id = ?", (exam_id, user["id"]))
    exam_row = cursor.fetchone()

    cursor.execute("""
        SELECT COUNT(t.id) as cnt
        FROM topics t
        JOIN subjects s ON t.subject_id = s.id
        WHERE s.exam_id = ?
    """, (exam_id,))
    cnt_row = cursor.fetchone()
    total_exam_topics = int(cnt_row["cnt"] or 0) if cnt_row else 0

    today = datetime.now().date()
    today_str = today.strftime("%Y-%m-%d")

    exam_date_str = (exam_row["exam_date"] if exam_row and exam_row["exam_date"] else None) or plan_dict.get("end_date")
    try:
        exam_dt = datetime.strptime(str(exam_date_str)[:10], "%Y-%m-%d").date() if exam_date_str else (today + timedelta(days=14))
    except Exception:
        exam_dt = today + timedelta(days=14)

    last_usable_date = max(today, exam_dt - timedelta(days=1))

    cursor.execute("""
        SELECT spt.*, t.topic_name, s.subject_name
        FROM study_plan_tasks spt
        LEFT JOIN topics t ON spt.topic_id = t.id
        LEFT JOIN subjects s ON t.subject_id = s.id
        WHERE spt.study_plan_id = ? AND spt.scheduled_date < ? AND spt.status != 'completed'
        ORDER BY spt.scheduled_date ASC,
                 CASE spt.activity_type
                    WHEN 'class' THEN 1
                    WHEN 'ai_class' THEN 1
                    WHEN 'learn_concept' THEN 1
                    WHEN 'practice' THEN 2
                    WHEN 'revision' THEN 3
                    ELSE 4
                 END ASC,
                 CASE spt.priority WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END ASC
    """, (plan["id"], today_str))
    missed_tasks = [dict(r) for r in cursor.fetchall()]

    if not missed_tasks:
        cursor.execute("""
            SELECT spt.*, t.topic_name, s.subject_name
            FROM study_plan_tasks spt
            LEFT JOIN topics t ON spt.topic_id = t.id
            LEFT JOIN subjects s ON t.subject_id = s.id
            WHERE spt.study_plan_id = ?
            ORDER BY spt.scheduled_date ASC, COALESCE(spt.start_time, '09:00') ASC
        """, (plan["id"],))
        all_tasks = [dict(r) for r in cursor.fetchall()]
        summary = _build_timetable_summary(exam_row, total_exam_topics, all_tasks)
        conn.close()
        return {
            "success": True,
            "rescheduled_count": 0,
            "rescheduled_tasks": [],
            "message": "No missed sessions found — your study plan and timetable are already on track.",
            "plan_summary": summary
        }

    try:
        avail_days_raw = json.loads(plan_dict.get("available_days") or '["mon","tue","wed","thu","fri","sat"]')
        allowed_days = {str(d).lower()[:3] for d in avail_days_raw} if avail_days_raw else {"mon", "tue", "wed", "thu", "fri", "sat"}
    except Exception:
        allowed_days = {"mon", "tue", "wed", "thu", "fri", "sat"}

    weekday_map = {0: "mon", 1: "tue", 2: "wed", 3: "thu", 4: "fri", 5: "sat", 6: "sun"}
    candidate_dates: List[str] = []
    curr_dt = today
    while curr_dt <= last_usable_date:
        if weekday_map[curr_dt.weekday()] in allowed_days:
            candidate_dates.append(curr_dt.strftime("%Y-%m-%d"))
        curr_dt += timedelta(days=1)

    if not candidate_dates:
        curr_dt = today
        while curr_dt <= last_usable_date:
            candidate_dates.append(curr_dt.strftime("%Y-%m-%d"))
            curr_dt += timedelta(days=1)

    daily_mins = max(60, int(plan_dict.get("daily_study_minutes") or 180))

    cursor.execute("""
        SELECT id, topic_id, scheduled_date, estimated_minutes, activity_type, title, start_time, end_time, notes, status
        FROM study_plan_tasks
        WHERE study_plan_id = ? AND NOT (scheduled_date < ? AND status != 'completed')
        ORDER BY scheduled_date ASC, COALESCE(start_time, '09:00') ASC
    """, (plan["id"], today_str))
    existing_tasks = [dict(r) for r in cursor.fetchall()]

    day_load_mins: Dict[str, int] = {d: 0 for d in candidate_dates}
    day_slot_count: Dict[str, int] = {d: 0 for d in candidate_dates}
    day_last_end_min: Dict[str, int] = {}
    pending_revs_by_topic: Dict[str, List[Dict[str, Any]]] = {}

    for t in existing_tasks:
        sd = t.get("scheduled_date")
        if not sd:
            continue
        if t.get("status") != "completed":
            day_load_mins[sd] = day_load_mins.get(sd, 0) + int(t.get("estimated_minutes") or 45)
        day_slot_count[sd] = day_slot_count.get(sd, 0) + 1
        try:
            end_str = (t.get("end_time") or "09:45")[:5]
            eh, em = map(int, end_str.split(":"))
            end_total = eh * 60 + em
            if end_total > day_last_end_min.get(sd, 0):
                day_last_end_min[sd] = end_total
        except Exception:
            pass
        if (t.get("activity_type") or "") == "revision" and t.get("status") != "completed" and t.get("topic_id"):
            pending_revs_by_topic.setdefault(t["topic_id"], []).append(t)

    standard_slots = [
        ("09:00", "09:45"), ("10:00", "10:45"), ("11:15", "12:00"),
        ("14:30", "15:15"), ("15:45", "16:30"), ("17:00", "17:45"),
        ("18:30", "19:15"), ("20:00", "20:45")
    ]

    def next_free_slot(date_str: str, duration_mins: int) -> tuple:
        idx = day_slot_count.get(date_str, 0)
        day_slot_count[date_str] = idx + 1
        last_end = day_last_end_min.get(date_str, 0)
        if idx < len(standard_slots):
            cand_start = standard_slots[idx][0]
            ch, cm = map(int, cand_start.split(":"))
            start_min = max(ch * 60 + cm, (last_end + 15) if last_end > 0 else 9 * 60)
        else:
            start_min = max(14 * 60, (last_end + 15) if last_end > 0 else 9 * 60)
        if start_min >= 22 * 60:
            start_min = 20 * 60 + ((idx % 4) * 15)
        end_min = min(23 * 60 + 45, start_min + max(15, duration_mins))
        day_last_end_min[date_str] = max(last_end, end_min)
        return f"{start_min // 60:02d}:{start_min % 60:02d}", f"{end_min // 60:02d}:{end_min % 60:02d}"

    total_missed_mins = sum(int(t.get("estimated_minutes") or 45) for t in missed_tasks)
    total_future_mins = sum(day_load_mins.get(d, 0) for d in candidate_dates)
    adaptive_cap = max(daily_mins, math.ceil((total_future_mins + total_missed_mins) / max(1, len(candidate_dates))) + 25)

    rescheduled_items = []
    rescheduled_class_dates: Dict[str, str] = {}
    now_str = datetime.now().isoformat()

    for task in missed_tasks:
        dur = int(task.get("estimated_minutes") or 45)
        old_date = task.get("scheduled_date")

        chosen_date = None
        for d in candidate_dates:
            if day_load_mins.get(d, 0) + dur <= adaptive_cap:
                chosen_date = d
                break
        if not chosen_date:
            chosen_date = min(candidate_dates, key=lambda d: day_load_mins.get(d, 0))

        day_load_mins[chosen_date] = day_load_mins.get(chosen_date, 0) + dur
        s_start, s_end = next_free_slot(chosen_date, dur)

        curr_notes = task.get("notes") or ""
        tag = f"[Rescheduled from {old_date} to {chosen_date}]"
        new_notes = curr_notes if tag in curr_notes else (f"{curr_notes} {tag}".strip())

        cursor.execute("""
            UPDATE study_plan_tasks SET
                original_date = COALESCE(original_date, scheduled_date),
                scheduled_date = ?,
                missed = 0,
                start_time = ?,
                end_time = ?,
                notes = ?
            WHERE id = ?
        """, (chosen_date, s_start, s_end, new_notes, task["id"]))

        if (task.get("activity_type") or "class") in ("class", "ai_class", "learn_concept") and task.get("topic_id"):
            tid = task["topic_id"]
            if tid not in rescheduled_class_dates or chosen_date > rescheduled_class_dates[tid]:
                rescheduled_class_dates[tid] = chosen_date

        rescheduled_items.append({
            "task_id": task["id"],
            "title": task.get("title") or task.get("topic_name") or "Study Session",
            "old_date": old_date,
            "new_date": chosen_date,
            "start_time": s_start,
            "end_time": s_end
        })

    # Keep R1/R2 spaced revisions strictly ordered after any newly rescheduled concept class
    for tid, class_date_str in rescheduled_class_dates.items():
        rev_list = pending_revs_by_topic.get(tid, [])
        if not rev_list:
            continue
        class_dt = datetime.strptime(class_date_str, "%Y-%m-%d").date()
        prev_rev_dt = class_dt
        for idx_rev, rev in enumerate(rev_list):
            try:
                rev_dt = datetime.strptime(str(rev["scheduled_date"])[:10], "%Y-%m-%d").date()
            except Exception:
                rev_dt = prev_rev_dt
            if rev_dt <= prev_rev_dt:
                step_days = 2 if idx_rev == 0 else 3
                new_rev_dt = min(last_usable_date, prev_rev_dt + timedelta(days=step_days))
                if new_rev_dt <= prev_rev_dt and last_usable_date > prev_rev_dt:
                    new_rev_dt = prev_rev_dt + timedelta(days=1)
                new_rev_str = new_rev_dt.strftime("%Y-%m-%d")
                if new_rev_str != rev["scheduled_date"]:
                    r_start, r_end = next_free_slot(new_rev_str, int(rev.get("estimated_minutes") or 25))
                    r_notes = rev.get("notes") or ""
                    r_tag = f"[Revision aligned after class on {class_date_str}]"
                    new_r_notes = r_notes if r_tag in r_notes else (f"{r_notes} {r_tag}".strip())
                    cursor.execute("""
                        UPDATE study_plan_tasks SET
                            original_date = COALESCE(original_date, scheduled_date),
                            scheduled_date = ?,
                            missed = 0,
                            start_time = ?,
                            end_time = ?,
                            notes = ?
                        WHERE id = ?
                    """, (new_rev_str, r_start, r_end, new_r_notes, rev["id"]))
                    day_load_mins[new_rev_str] = day_load_mins.get(new_rev_str, 0) + int(rev.get("estimated_minutes") or 25)
                prev_rev_dt = new_rev_dt
            else:
                prev_rev_dt = rev_dt

    cursor.execute(
        "UPDATE study_plans SET last_replan_at = ?, missed_tasks_count = 0 WHERE id = ?",
        (now_str, plan["id"])
    )
    conn.commit()

    cursor.execute("""
        SELECT spt.*, t.topic_name, s.subject_name
        FROM study_plan_tasks spt
        LEFT JOIN topics t ON spt.topic_id = t.id
        LEFT JOIN subjects s ON t.subject_id = s.id
        WHERE spt.study_plan_id = ?
        ORDER BY spt.scheduled_date ASC, COALESCE(spt.start_time, '09:00') ASC
    """, (plan["id"],))
    updated_tasks = [dict(r) for r in cursor.fetchall()]
    plan_summary = _build_timetable_summary(exam_row, total_exam_topics, updated_tasks)

    conn.close()
    return {
        "success": True,
        "rescheduled_count": len(rescheduled_items),
        "rescheduled_tasks": rescheduled_items,
        "message": f"Automatically rescheduled {len(rescheduled_items)} missed study sessions across upcoming dates and updated your timetable.",
        "plan_summary": plan_summary
    }


def get_previous_year_papers(
    exam_id: str,
    year: Optional[int] = None,
    subject: Optional[str] = None,
    paper_type: Optional[str] = None,
    verification_status: Optional[str] = None,
    user: dict = Depends(get_current_user)
):
    conn = get_db()
    cursor = conn.cursor()

    query = "SELECT * FROM previous_year_papers WHERE exam_id = ?"
    params = [exam_id]

    if year:
        query += " AND year = ?"
        params.append(year)
    if subject and subject != "all":
        query += " AND subject_name = ?"
        params.append(subject)
    if paper_type and paper_type != "all":
        query += " AND paper_type = ?"
        params.append(paper_type)
    if verification_status and verification_status != "all":
        query += " AND verification_status = ?"
        params.append(verification_status)

    query += " ORDER BY year DESC, paper_name ASC"
    cursor.execute(query, params)
    rows = cursor.fetchall()

    papers = []
    for r in rows:
        d = dict(r)
        cursor.execute("SELECT COUNT(*) as q_cnt FROM pyp_questions WHERE paper_id = ?", (d["id"],))
        q_row = cursor.fetchone()
        d["question_count"] = q_row["q_cnt"] if q_row else d["total_questions"]
        d["title"] = d["paper_name"]
        papers.append(d)

    conn.close()
    return {"papers": papers}


def _resolve_subject_topics_for_paper(
    cursor: Any,
    exam_id: str,
    subject_hint: Optional[str],
    title_hint: Optional[str]
) -> tuple:
    cursor.execute("""
        SELECT t.id, t.id as topic_id, t.topic_name, t.difficulty, t.importance,
               s.id as subject_id, s.subject_name, t.unit_id
        FROM topics t
        JOIN subjects s ON t.subject_id = s.id
        WHERE s.exam_id = ?
        ORDER BY s.display_order ASC, t.display_order ASC
    """, (exam_id,))
    all_topics = [dict(r) for r in cursor.fetchall()]

    cursor.execute("SELECT id, subject_name FROM subjects WHERE exam_id = ? ORDER BY display_order ASC", (exam_id,))
    all_subjects = [dict(r) for r in cursor.fetchall()]

    subj_clean = (subject_hint or "").strip()
    is_generic_subj = not subj_clean or subj_clean.lower() in ("all", "all subjects", "general")

    def matches_subject(candidate: str, needle: str) -> bool:
        c = candidate.lower().strip()
        n = needle.lower().strip()
        if not c or not n:
            return False
        if c == n or c.startswith(n) or n.startswith(c):
            return True
        if n in c or c in n:
            return True
        tokens = [tok for tok in re.split(r"[^a-z0-9]+", n) if len(tok) >= 3]
        return any(tok in c for tok in tokens)

    search_needle = title_hint or "" if is_generic_subj else subj_clean
    matched_topics: List[Dict[str, Any]] = []
    resolved_subject_name = subj_clean if not is_generic_subj else (title_hint or "All Subjects")

    if search_needle and all_topics:
        sn_lower = search_needle.lower().strip()
        exact_subjs = [s["subject_name"] for s in all_subjects if (s.get("subject_name") or "").lower().strip() == sn_lower]
        if exact_subjs:
            clean_subjs = exact_subjs
            matching_subjs = exact_subjs
        else:
            matching_subjs = [s["subject_name"] for s in all_subjects if matches_subject(s.get("subject_name") or "", search_needle)]
            # Prefer clean subject names over sub-bullet headings (e.g. "- Math Functions")
            clean_subjs = [s for s in matching_subjs if not s.strip().startswith("-")]
            # For math/mathematics queries, prefer full "Mathematics" subject over mixed shorthand if available
            if sn_lower in ("math", "maths", "mathematics"):
                canon_math = [s for s in clean_subjs if s.lower().strip() == "mathematics"]
                if canon_math:
                    clean_subjs = canon_math
        effective_subj_names = set(clean_subjs or matching_subjs)
        matched_topics = [
            {**t, "topic_name": (t.get("topic_name") or "").replace("\u200b", "").strip()}
            for t in all_topics
            if (t.get("subject_name") or "") in effective_subj_names
        ]
        # Prefer authentic syllabus chapters/topics over exam schedule metadata noise
        noise_words = {"pre board", "pre board i", "pre board ii", "half yearly", "mid term", "examination"}
        filtered_topics = [
            t for t in matched_topics
            if (t.get("topic_name") or "").lower().strip() not in noise_words
            and not any(nw in (t.get("topic_name") or "").lower() for nw in ("pre board", "half yearly", "mid term"))
            and len((t.get("topic_name") or "").strip()) >= 3
        ]
        if filtered_topics:
            matched_topics = filtered_topics
        if matched_topics:
            if not is_generic_subj:
                resolved_subject_name = subj_clean
            elif clean_subjs or matching_subjs:
                pool_names = clean_subjs or matching_subjs
                matched_subjs_sorted = sorted(pool_names, key=lambda x: (x.lower() != (title_hint or "").lower().strip(), len(x)))
                resolved_subject_name = matched_subjs_sorted[0]

    if not matched_topics:
        matched_topics = [{**t, "topic_name": (t.get("topic_name") or "").replace("\u200b", "").strip()} for t in all_topics]

    return resolved_subject_name, matched_topics


async def ensure_pyp_questions(
    paper_id: str,
    user: dict,
    force_regenerate: bool = False,
    subject_override: Optional[str] = None,
    num_questions_override: Optional[int] = None,
) -> List[Dict[str, Any]]:
    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM previous_year_papers WHERE id = ?", (paper_id,))
    paper = cursor.fetchone()
    if not paper:
        conn.close()
        raise HTTPException(status_code=404, detail="Paper not found.")

    paper_dict = dict(paper)

    if not force_regenerate:
        cursor.execute("SELECT * FROM pyp_questions WHERE paper_id = ? ORDER BY question_number ASC", (paper_id,))
        existing_rows = cursor.fetchall()
        if existing_rows:
            questions = []
            has_stale_placeholder = False
            for q in existing_rows:
                qd = dict(q)
                try:
                    qd["options"] = json.loads(qd["options"]) if isinstance(qd["options"], str) else (qd["options"] or [])
                except Exception:
                    qd["options"] = []
                if (qd.get("question_text") or "").strip() in ("", "Question") or (qd.get("correct_answer") not in qd["options"] and len(qd["options"]) > 0):
                    has_stale_placeholder = True
                questions.append(qd)
            if not has_stale_placeholder:
                conn.close()
                return questions
            force_regenerate = True

    cursor.execute("SELECT * FROM exams WHERE id = ?", (paper_dict["exam_id"],))
    exam_row = cursor.fetchone()
    exam_dict = dict(exam_row) if exam_row else {"exam_name": paper_dict.get("exam_name") or "Target Exam", "education_level": "competitive"}

    subject_hint = subject_override or paper_dict.get("subject_name")
    resolved_subject, subject_topics = _resolve_subject_topics_for_paper(
        cursor=cursor,
        exam_id=paper_dict["exam_id"],
        subject_hint=subject_hint,
        title_hint=paper_dict.get("paper_name")
    )

    target_count = max(5, min(50, int(num_questions_override or paper_dict.get("total_questions") or 25)))
    active_key = resolve_api_key(None, user)

    generated = await ai_service.generate_predicted_practice_paper_content(
        exam_name=exam_dict.get("exam_name") or "Target Examination",
        education_level=exam_dict.get("education_level") or "competitive",
        subject_name=resolved_subject,
        topics=subject_topics,
        generation_mode="full_syllabus",
        num_questions=target_count,
        duration_mins=int(paper_dict.get("duration_minutes") or 120),
        api_key=active_key
    )
    gen_questions = generated.get("questions") or []

    if force_regenerate:
        cursor.execute("DELETE FROM pyp_questions WHERE paper_id = ?", (paper_id,))

    q_records = []
    formatted_questions = []
    total_marks = 0.0
    for idx, q in enumerate(gen_questions, 1):
        q_id = "pypq_" + secrets.token_hex(6)
        opts = q.get("options") if isinstance(q.get("options"), list) else ["Option A", "Option B", "Option C", "Option D"]
        q_text = str(q.get("question_text") or q.get("question") or f"Concept Question #{idx}").strip()
        raw_ca = q.get("correct_answer")
        if isinstance(raw_ca, int) and 0 <= raw_ca < len(opts):
            correct_ans = opts[raw_ca]
        elif str(raw_ca).isdigit() and 0 <= int(str(raw_ca)) < len(opts):
            correct_ans = opts[int(str(raw_ca))]
        elif str(raw_ca) in opts:
            correct_ans = str(raw_ca)
        else:
            correct_ans = opts[0]
        marks = float(q.get("marks") or 4.0)
        neg = float(q.get("negative_marks") if q.get("negative_marks") is not None else 1.0)
        total_marks += marks
        t_name = str(q.get("topic_name") or "Core Concept").replace("\u200b", "").strip()
        s_name = str(q.get("subject_name") or resolved_subject).strip()
        rec = (
            q_id,
            paper_id,
            q.get("subject_id"),
            q.get("unit_id"),
            q.get("topic_id"),
            idx,
            q_text,
            "single_choice",
            json.dumps(opts),
            correct_ans,
            q.get("explanation", ""),
            q.get("difficulty", "medium"),
            marks,
            neg,
            t_name,
            s_name,
        )
        q_records.append(rec)
        formatted_questions.append({
            "id": q_id,
            "paper_id": paper_id,
            "subject_id": q.get("subject_id"),
            "unit_id": q.get("unit_id"),
            "topic_id": q.get("topic_id"),
            "question_number": idx,
            "question_text": q_text,
            "question_type": "single_choice",
            "options": opts,
            "correct_answer": correct_ans,
            "explanation": q.get("explanation", ""),
            "difficulty": q.get("difficulty", "medium"),
            "marks": marks,
            "negative_marks": neg,
            "topic_name": t_name,
            "subject_name": s_name,
        })

    if q_records:
        cursor.executemany("""
            INSERT INTO pyp_questions (
                id, paper_id, subject_id, unit_id, topic_id, question_number,
                question_text, question_type, options, correct_answer,
                explanation, difficulty, marks, negative_marks, topic_name, subject_name
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, q_records)
        new_subject_col = resolved_subject if (subject_override or (paper_dict.get("subject_name") in (None, "", "All Subjects") and resolved_subject not in ("All Subjects", ""))) else paper_dict.get("subject_name")
        cursor.execute(
            "UPDATE previous_year_papers SET total_questions = ?, total_marks = ?, subject_name = ? WHERE id = ?",
            (len(q_records), total_marks, new_subject_col or "All Subjects", paper_id)
        )

    conn.commit()
    conn.close()
    return formatted_questions


async def create_previous_year_paper(req: PYPCreateRequest, user: dict = Depends(get_current_user)):
    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("SELECT exam_name FROM exams WHERE id = ?", (req.exam_id,))
    exam = cursor.fetchone()
    exam_name = exam["exam_name"] if exam else "Target Examination"

    paper_id = "pyp_" + secrets.token_hex(6)
    now_str = datetime.now().isoformat()

    cursor.execute("""
        INSERT INTO previous_year_papers (
            id, exam_id, exam_name, year, paper_name, paper_type,
            subject_name, duration_minutes, total_questions, total_marks,
            source, verification_status, file_path, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        paper_id,
        req.exam_id,
        exam_name,
        req.year,
        req.title,
        req.paper_type or "official",
        req.subject or "All Subjects",
        req.duration_minutes or 120,
        len(req.questions) if req.questions else (req.total_questions or 25),
        req.total_marks or 100.0,
        req.source or "Official Examination Board",
        req.verification_status or "verified",
        None,
        now_str
    ))

    if req.questions:
        q_records = []
        for idx, q in enumerate(req.questions, 1):
            q_id = "pypq_" + secrets.token_hex(6)
            q_records.append((
                q_id,
                paper_id,
                q.get("subject_id"),
                q.get("unit_id"),
                q.get("topic_id"),
                idx,
                q.get("question_text", "Sample Question"),
                q.get("question_type", "single_choice"),
                json.dumps(q.get("options", ["A", "B", "C", "D"])),
                q.get("correct_answer", "A"),
                q.get("explanation", ""),
                q.get("difficulty", "medium"),
                float(q.get("marks", 2.0)),
                float(q.get("negative_marks", 0.5)),
                q.get("topic_name", "General"),
                q.get("subject_name", req.subject or "All Subjects")
            ))
        cursor.executemany("""
            INSERT INTO pyp_questions (
                id, paper_id, subject_id, unit_id, topic_id, question_number,
                question_text, question_type, options, correct_answer,
                explanation, difficulty, marks, negative_marks, topic_name, subject_name
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, q_records)
        conn.commit()
        conn.close()
    else:
        conn.commit()
        conn.close()
        await ensure_pyp_questions(paper_id, user, force_regenerate=False, subject_override=req.subject)

    return {
        "success": True,
        "message": f"Paper '{req.title}' created with complete syllabus questions.",
        "paper_id": paper_id
    }


async def get_pyp_paper_detail(paper_id: str, user: dict = Depends(get_current_user)):
    questions = await ensure_pyp_questions(paper_id, user, force_regenerate=False)

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM previous_year_papers WHERE id = ?", (paper_id,))
    paper = cursor.fetchone()
    conn.close()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found.")

    paper_dict = dict(paper)
    paper_dict["title"] = paper_dict["paper_name"]
    paper_dict["questions"] = questions
    return {"paper": paper_dict}


async def generate_pyp_paper_questions(
    paper_id: str,
    subject: Optional[str] = None,
    num_questions: Optional[int] = None,
    force_regenerate: bool = True,
    user: dict = Depends(get_current_user)
):
    questions = await ensure_pyp_questions(
        paper_id=paper_id,
        user=user,
        force_regenerate=force_regenerate,
        subject_override=subject,
        num_questions_override=num_questions
    )
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM previous_year_papers WHERE id = ?", (paper_id,))
    paper = cursor.fetchone()
    conn.close()
    paper_dict = dict(paper) if paper else {"id": paper_id}
    paper_dict["title"] = paper_dict.get("paper_name")
    paper_dict["questions"] = questions
    return {"success": True, "paper": paper_dict, "questions_count": len(questions)}


def get_pyp_trend_analysis(exam_id: str, refresh: Optional[bool] = False, user: dict = Depends(get_current_user)):
    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM exams WHERE id = ?", (exam_id,))
    exam = cursor.fetchone()
    if not exam:
        conn.close()
        raise HTTPException(status_code=404, detail="Exam not found.")

    cursor.execute("""
        SELECT * FROM topic_trend_analysis
        WHERE exam_id = ?
        ORDER BY frequency_count DESC, weightage_percent DESC
    """, (exam_id,))
    existing_trends = cursor.fetchall()

    if existing_trends and not refresh:
        results = []
        for r in existing_trends:
            rd = dict(r)
            try:
                rd["years_appeared"] = json.loads(rd["years_appeared"])
            except Exception:
                rd["years_appeared"] = []
            rd["importance_category"] = rd["frequency_category"]
            rd["weightage_percentage"] = rd["weightage_percent"]
            results.append(rd)

        cursor.execute("SELECT COUNT(DISTINCT id) as p_cnt, MIN(year) as min_yr, MAX(year) as max_yr FROM previous_year_papers WHERE exam_id = ?", (exam_id,))
        p_stats = cursor.fetchone()
        conn.close()

        papers_count = p_stats["p_cnt"] if p_stats else 0
        min_y = p_stats["min_yr"] or 2020
        max_y = p_stats["max_yr"] or 2024

        return {
            "exam_id": exam_id,
            "papers_analyzed": papers_count,
            "years_covered": f"{min_y}–{max_y}" if papers_count > 0 else "None",
            "topics_count": len(results),
            "trends": results
        }

    cursor.execute("""
        SELECT pq.*, t.topic_name
        FROM pyp_questions pq
        JOIN previous_year_papers p ON pq.paper_id = p.id
        LEFT JOIN topics t ON pq.topic_id = t.id
        WHERE p.exam_id = ?
    """, (exam_id,))
    pyp_questions = [dict(r) for r in cursor.fetchall()]

    cursor.execute("""
        SELECT t.id, t.topic_name, t.importance, t.difficulty, s.id as subject_id, s.subject_name
        FROM topics t
        JOIN subjects s ON t.subject_id = s.id
        WHERE s.exam_id = ?
    """, (exam_id,))
    syllabus_topics = [dict(r) for r in cursor.fetchall()]

    cursor.execute("""
        SELECT topic_id FROM topic_progress
        WHERE user_id = ? AND stage < 3
    """, (user["id"],))
    weak_topic_ids = [r["topic_id"] for r in cursor.fetchall()]

    trend_analysis = ai_service.compute_pyp_trend_analysis(
        pyp_questions=pyp_questions,
        syllabus_topics=syllabus_topics,
        user_weak_topics=weak_topic_ids
    )

    cursor.execute("DELETE FROM topic_trend_analysis WHERE exam_id = ?", (exam_id,))
    now_str = datetime.now().isoformat()
    trend_records = []
    for t in trend_analysis:
        tta_id = "tta_" + secrets.token_hex(6)
        trend_records.append((
            tta_id,
            exam_id,
            t["topic_id"],
            t.get("subject_name", "General"),
            t["topic_name"],
            t.get("frequency_count", 0),
            t.get("importance_category", "moderate"),
            json.dumps(t.get("years_appeared", [])),
            t.get("weightage_percentage", 0.0),
            t.get("evidence_notes", ""),
            "Prioritize deep concept review and PYP practice" if t.get("importance_category") == "high_historical_frequency" else "Regular practice and revision",
            now_str
        ))

    if trend_records:
        cursor.executemany("""
            INSERT INTO topic_trend_analysis (
                id, exam_id, topic_id, subject_name, topic_name,
                frequency_count, frequency_category, years_appeared,
                weightage_percent, evidence_notes, recommended_action, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, trend_records)

    conn.commit()

    cursor.execute("""
        SELECT * FROM topic_trend_analysis
        WHERE exam_id = ?
        ORDER BY frequency_count DESC, weightage_percent DESC
    """, (exam_id,))
    fresh_trends = [dict(r) for r in cursor.fetchall()]
    for r in fresh_trends:
        try:
            r["years_appeared"] = json.loads(r["years_appeared"])
        except Exception:
            r["years_appeared"] = []
        r["importance_category"] = r["frequency_category"]
        r["weightage_percentage"] = r["weightage_percent"]

    cursor.execute("SELECT COUNT(DISTINCT id) as p_cnt, MIN(year) as min_yr, MAX(year) as max_yr FROM previous_year_papers WHERE exam_id = ?", (exam_id,))
    p_stats = cursor.fetchone()
    conn.close()

    papers_count = p_stats["p_cnt"] if p_stats else 0
    min_y = p_stats["min_yr"] or 2020
    max_y = p_stats["max_yr"] or 2024

    return {
        "exam_id": exam_id,
        "papers_analyzed": papers_count,
        "years_covered": f"{min_y}–{max_y}" if papers_count > 0 else "None",
        "topics_count": len(fresh_trends),
        "trends": fresh_trends
    }


async def generate_ai_predicted_paper(req: PredictedPaperGenerateRequest, user: dict = Depends(get_current_user)):
    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM exams WHERE id = ?", (req.exam_id,))
    exam = cursor.fetchone()
    if not exam:
        conn.close()
        raise HTTPException(status_code=404, detail="Exam not found.")

    exam_dict = dict(exam)
    edu_level = exam_dict.get("education_level") or "competitive"

    cursor.execute("""
        SELECT t.id, t.topic_name, t.difficulty, t.importance, s.subject_name
        FROM topics t
        JOIN subjects s ON t.subject_id = s.id
        WHERE s.exam_id = ?
    """, (req.exam_id,))
    topics = [dict(r) for r in cursor.fetchall()]

    if not topics:
        conn.close()
        raise HTTPException(status_code=400, detail="No syllabus topics found for this exam.")

    cursor.execute("SELECT topic_id, frequency_count, frequency_category as importance_category FROM topic_trend_analysis WHERE exam_id = ?", (req.exam_id,))
    trend_rows = [dict(r) for r in cursor.fetchall()]

    cursor.execute("""
        SELECT t.topic_name
        FROM topic_progress tp
        JOIN topics t ON tp.topic_id = t.id
        WHERE tp.user_id = ? AND tp.stage < 3
    """, (user["id"],))
    weak_topics = [r["topic_name"] for r in cursor.fetchall()]

    num_q = min(50, max(5, req.num_questions or 20))
    active_key = resolve_api_key(None, user)
    generated_paper = await ai_service.generate_predicted_practice_paper_content(
        exam_name=exam_dict["exam_name"],
        education_level=edu_level,
        subject_name=req.subject_name or "All Subjects",
        generation_mode=req.generation_mode or "exam_pattern",
        topics=topics,
        trend_data=trend_rows,
        weak_topics=weak_topics,
        num_questions=num_q,
        duration_mins=req.time_limit_mins or 60,
        api_key=active_key
    )

    paper_id = "pred_" + secrets.token_hex(6)
    now_str = datetime.now().isoformat()
    mandatory_disclaimer = "AI-generated predicted practice paper — not an official examination paper or a guaranteed prediction of the upcoming exam."

    cursor.execute("""
        INSERT INTO predicted_papers (
            id, user_id, exam_id, title, generation_mode, target_date,
            duration_minutes, total_questions, total_marks, negative_marking_enabled,
            questions_json, disclaimer, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
    """, (
        paper_id,
        user["id"],
        req.exam_id,
        generated_paper.get("title", f"AI Predicted Practice Paper — {exam_dict['exam_name']}"),
        req.generation_mode or "exam_pattern",
        req.target_date or exam_dict.get("exam_date"),
        req.time_limit_mins or 60,
        len(generated_paper.get("questions", [])),
        len(generated_paper.get("questions", [])) * 2.0,
        json.dumps(generated_paper.get("questions", [])),
        mandatory_disclaimer,
        now_str
    ))

    conn.commit()
    conn.close()

    generated_paper["id"] = paper_id
    generated_paper["disclaimer"] = mandatory_disclaimer
    return {"paper": generated_paper}


def get_predicted_paper_detail(paper_id: str, user: dict = Depends(get_current_user)):
    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM predicted_papers WHERE id = ? AND user_id = ?", (paper_id, user["id"]))
    paper = cursor.fetchone()
    if not paper:
        conn.close()
        raise HTTPException(status_code=404, detail="Predicted paper not found.")

    paper_dict = dict(paper)
    try:
        paper_dict["questions"] = json.loads(paper_dict["questions_json"])
    except Exception:
        paper_dict["questions"] = []

    conn.close()
    return {"paper": paper_dict}


def list_predicted_papers(exam_id: str, user: dict = Depends(get_current_user)):
    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT id, exam_id, title, generation_mode, target_date,
               duration_minutes, total_questions, total_marks, disclaimer, created_at
        FROM predicted_papers
        WHERE exam_id = ? AND user_id = ?
        ORDER BY created_at DESC
    """, (exam_id, user["id"]))
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()

    return {"papers": rows}


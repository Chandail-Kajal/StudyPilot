'use client';

import React, { useState, useEffect } from 'react';
import { Exam } from '@/types';
import { api } from '@/lib/api';
import { Icon } from '../Icons';

interface PreviousYearPapersViewProps {
  token: string | null;
  activeExam: Exam | null;
  onNavigate: (view: string) => void;
  showToast: (msg: string) => void;
  onLaunchPaperTest?: (paper: any, mode: 'timed' | 'practice') => void;
}

export const PreviousYearPapersView: React.FC<PreviousYearPapersViewProps> = ({
  token,
  activeExam,
  onNavigate,
  showToast,
  onLaunchPaperTest
}) => {
  const [papers, setPapers] = useState<any[]>([]);
  const [examSubjects, setExamSubjects] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [selectedPaper, setSelectedPaper] = useState<any | null>(null);
  const [viewDetailModal, setViewDetailModal] = useState(false);
  const [detailLoading, setDetailLoading] = useState(false);
  const [regeneratingId, setRegeneratingId] = useState<string | null>(null);

  // Filters
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedYear, setSelectedYear] = useState<string>('all');
  const [selectedType, setSelectedType] = useState<string>('all');
  const [selectedVerification, setSelectedVerification] = useState<string>('all');

  // Upload PYP Modal
  const [showUploadModal, setShowUploadModal] = useState(false);
  const [uploadTitle, setUploadTitle] = useState('');
  const [uploadYear, setUploadYear] = useState<number>(2023);
  const [uploadSubject, setUploadSubject] = useState('All Subjects');
  const [uploadSource, setUploadSource] = useState('Official Examination Board');
  const [uploadPaperType, setUploadPaperType] = useState('official');
  const [uploadDuration, setUploadDuration] = useState<number>(120);
  const [uploadQuestionsCount, setUploadQuestionsCount] = useState<number>(25);
  const [creatingPaper, setCreatingPaper] = useState(false);

  // Quick Subject Syllabus Paper Generator Modal
  const [showGenSubjectModal, setShowGenSubjectModal] = useState(false);
  const [genSubject, setGenSubject] = useState('');
  const [genNumQuestions, setGenNumQuestions] = useState<number>(25);
  const [genDuration, setGenDuration] = useState<number>(90);
  const [generatingPaper, setGeneratingPaper] = useState(false);

  // Interactive Attempt Mode (CBT Simulation) state
  const [attemptPaper, setAttemptPaper] = useState<any | null>(null);
  const [attemptLoadingId, setAttemptLoadingId] = useState<string | null>(null);
  const [currentQIdx, setCurrentQIdx] = useState<number>(0);
  const [attemptAnswers, setAttemptAnswers] = useState<Record<string, string>>({});
  const [flaggedIds, setFlaggedIds] = useState<Set<string>>(new Set());
  const [timeLeftSecs, setTimeLeftSecs] = useState<number>(0);
  const [attemptResult, setAttemptResult] = useState<any | null>(null);

  const loadSubjects = async () => {
    if (!token || !activeExam) return;
    try {
      const res = await api.getSyllabusHierarchy(token, activeExam.id);
      const list = (res.subjects || []).map((s: any) => s.subject_name).filter(Boolean);
      const unique = Array.from(new Set<string>(list));
      setExamSubjects(unique);
      if (unique.length > 0 && !genSubject) {
        setGenSubject(unique[0]);
      }
    } catch {
      setExamSubjects([]);
    }
  };

  const loadPapers = async () => {
    if (!token || !activeExam) return;
    setLoading(true);
    try {
      const filters: any = {};
      if (selectedYear !== 'all') filters.year = parseInt(selectedYear);
      if (selectedType !== 'all') filters.paper_type = selectedType;
      if (selectedVerification !== 'all') filters.verification_status = selectedVerification;

      const res = await api.getPreviousYearPapers(token, activeExam.id, filters);
      setPapers(res.papers || []);
    } catch (e: any) {
      showToast(e.message || 'Failed to load previous-year papers');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadPapers();
  }, [token, activeExam, selectedYear, selectedType, selectedVerification]);

  useEffect(() => {
    loadSubjects();
  }, [token, activeExam?.id]);

  // Timer tick when attempting a paper
  useEffect(() => {
    if (!attemptPaper || attemptResult) return;
    if (timeLeftSecs <= 0) {
      handleSubmitAttempt();
      return;
    }
    const timer = setTimeout(() => setTimeLeftSecs(prev => prev - 1), 1000);
    return () => clearTimeout(timer);
  }, [attemptPaper, attemptResult, timeLeftSecs]);

  const handleOpenDetail = async (paperId: string) => {
    if (!token) return;
    setDetailLoading(true);
    setViewDetailModal(true);
    try {
      const res = await api.getPreviousYearPaperDetail(token, paperId);
      setSelectedPaper(res.paper);
      loadPapers();
    } catch (e: any) {
      showToast(e.message || 'Failed to load paper questions');
      setViewDetailModal(false);
    } finally {
      setDetailLoading(false);
    }
  };

  const handleRegenerateQuestions = async (paper: any) => {
    if (!token || !paper?.id) return;
    setRegeneratingId(paper.id);
    try {
      const res = await api.generatePypPaperQuestions(token, paper.id, {
        subject: paper.subject_name && paper.subject_name !== 'All Subjects' ? paper.subject_name : paper.title || paper.paper_name,
        num_questions: paper.total_questions || 25,
        force_regenerate: true
      });
      setSelectedPaper(res.paper);
      showToast(`Generated ${res.questions_count || res.paper?.questions?.length || 0} complete syllabus questions!`);
      loadPapers();
    } catch (e: any) {
      showToast(e.message || 'Failed to regenerate questions');
    } finally {
      setRegeneratingId(null);
    }
  };

  const handleStartAttempt = async (paper: any) => {
    if (!token) return;
    setAttemptLoadingId(paper.id);
    try {
      const res = await api.getPreviousYearPaperDetail(token, paper.id);
      const fullPaper = res.paper;
      if (!fullPaper?.questions || fullPaper.questions.length === 0) {
        showToast('Could not generate questions for this subject yet.');
        return;
      }
      setViewDetailModal(false);
      setAttemptPaper(fullPaper);
      setAttemptAnswers({});
      setFlaggedIds(new Set());
      setCurrentQIdx(0);
      setAttemptResult(null);
      setTimeLeftSecs((fullPaper.duration_minutes || 90) * 60);
      if (onLaunchPaperTest) {
        onLaunchPaperTest(fullPaper, 'timed');
      }
      loadPapers();
    } catch (e: any) {
      showToast(e.message || 'Failed to load paper questions for attempt');
    } finally {
      setAttemptLoadingId(null);
    }
  };

  const handleSubmitAttempt = () => {
    if (!attemptPaper) return;
    const questions = attemptPaper.questions || [];
    let correct = 0;
    let incorrect = 0;
    let unanswered = 0;
    let score = 0;
    let maxMarks = 0;
    const weakTopics = new Set<string>();
    const breakdown: any[] = [];

    questions.forEach((q: any, idx: number) => {
      const qKey = q.id || String(idx);
      const chosen = attemptAnswers[qKey];
      const marks = Number(q.marks || 4);
      const neg = Number(q.negative_marks ?? 1);
      maxMarks += marks;

      if (!chosen) {
        unanswered++;
        breakdown.push({ ...q, chosen: null, is_correct: null, marks_awarded: 0 });
      } else if (chosen === q.correct_answer) {
        correct++;
        score += marks;
        breakdown.push({ ...q, chosen, is_correct: true, marks_awarded: marks });
      } else {
        incorrect++;
        score -= neg;
        if (q.topic_name) weakTopics.add(q.topic_name);
        breakdown.push({ ...q, chosen, is_correct: false, marks_awarded: -neg });
      }
    });

    const pct = maxMarks > 0 ? Math.max(0, Math.round((score / maxMarks) * 100)) : 0;
    setAttemptResult({
      correct,
      incorrect,
      unanswered,
      total_questions: questions.length,
      score: Math.max(0, Math.round(score * 10) / 10),
      max_marks: maxMarks,
      percentage: pct,
      weak_topics: Array.from(weakTopics),
      breakdown
    });
  };

  const handleCreatePaper = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token || !activeExam || !uploadTitle.trim()) return;
    setCreatingPaper(true);
    try {
      await api.createPreviousYearPaper(token, {
        exam_id: activeExam.id,
        title: uploadTitle.trim(),
        year: uploadYear,
        subject: uploadSubject.trim() || 'All Subjects',
        paper_type: uploadPaperType,
        duration_minutes: uploadDuration,
        total_questions: uploadQuestionsCount,
        source: uploadSource.trim(),
        verification_status: 'verified'
      });
      showToast(`Paper '${uploadTitle}' added with full-syllabus questions!`);
      setShowUploadModal(false);
      setUploadTitle('');
      loadPapers();
    } catch (e: any) {
      showToast(e.message || 'Failed to add paper');
    } finally {
      setCreatingPaper(false);
    }
  };

  const handleGenerateSubjectPaper = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token || !activeExam || !genSubject.trim()) return;
    setGeneratingPaper(true);
    try {
      const subj = genSubject.trim();
      const createRes = await api.createPreviousYearPaper(token, {
        exam_id: activeExam.id,
        title: `${subj} — Complete Syllabus Paper`,
        year: new Date().getFullYear(),
        subject: subj,
        paper_type: 'practice',
        duration_minutes: genDuration,
        total_questions: genNumQuestions,
        source: `${activeExam.exam_name} Complete Syllabus`,
        verification_status: 'verified'
      });
      setShowGenSubjectModal(false);
      await loadPapers();
      if (createRes.paper_id) {
        await handleStartAttempt({ id: createRes.paper_id, title: `${subj} — Complete Syllabus Paper` });
      }
    } catch (e: any) {
      showToast(e.message || 'Failed to generate complete syllabus paper');
    } finally {
      setGeneratingPaper(false);
    }
  };

  if (!activeExam) {
    return (
      <div className="view-container" style={{ padding: '40px', textAlign: 'center' }}>
        <div className="card" style={{ maxWidth: '500px', margin: '40px auto', padding: '36px' }}>
          <Icon name="award" size={40} />
          <h2 style={{ marginTop: '16px' }}>Select an Examination</h2>
          <p style={{ color: 'var(--muted)', margin: '12px 0 20px' }}>
            Please select an active examination to browse its verified previous-year papers.
          </p>
          <button className="btn primary" onClick={() => onNavigate('exams')}>
            Go to My Exams
          </button>
        </div>
      </div>
    );
  }

  const filteredPapers = papers.filter(p => {
    if (!searchQuery) return true;
    const q = searchQuery.toLowerCase();
    return (
      p.paper_name?.toLowerCase().includes(q) ||
      p.title?.toLowerCase().includes(q) ||
      String(p.year).includes(q) ||
      p.source?.toLowerCase().includes(q)
    );
  });

  // ACTIVE INTERACTIVE CBT PAPER ATTEMPT MODE
  if (attemptPaper) {
    const questions = attemptPaper.questions || [];
    const padNum = (n: number) => String(n).padStart(2, '0');
    const timerStr = `${padNum(Math.floor(timeLeftSecs / 3600))}:${padNum(Math.floor((timeLeftSecs % 3600) / 60))}:${padNum(timeLeftSecs % 60)}`;

    if (attemptResult) {
      return (
        <div className="view-container" style={{ padding: '24px', maxWidth: '1040px', margin: '0 auto' }}>
          <div className="card" style={{ padding: '24px', marginBottom: '20px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px', marginBottom: '16px' }}>
              <div>
                <div style={{ fontSize: '12px', fontWeight: 700, color: 'var(--accent)', textTransform: 'uppercase' }}>
                  Completed Syllabus Paper Scorecard
                </div>
                <h1 style={{ margin: '4px 0 0', fontSize: '22px', fontWeight: 800 }}>
                  {attemptPaper.title || attemptPaper.paper_name} ({attemptPaper.subject_name || 'Complete Syllabus'})
                </h1>
              </div>
              <button className="btn primary" onClick={() => setAttemptPaper(null)}>
                &larr; Back to Papers Library
              </button>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 160px), 1fr))', gap: '12px', marginBottom: '16px' }}>
              <div style={{ padding: '14px', borderRadius: '10px', background: 'var(--surface2)', border: '1px solid var(--line)' }}>
                <div style={{ fontSize: '11px', color: 'var(--muted)', fontWeight: 700 }}>SCORE</div>
                <div style={{ fontSize: '24px', fontWeight: 800, color: 'var(--accent)' }}>{attemptResult.score} / {attemptResult.max_marks}</div>
              </div>
              <div style={{ padding: '14px', borderRadius: '10px', background: 'var(--surface2)', border: '1px solid var(--line)' }}>
                <div style={{ fontSize: '11px', color: 'var(--muted)', fontWeight: 700 }}>ACCURACY</div>
                <div style={{ fontSize: '24px', fontWeight: 800, color: 'var(--good)' }}>{attemptResult.percentage}%</div>
              </div>
              <div style={{ padding: '14px', borderRadius: '10px', background: 'var(--surface2)', border: '1px solid var(--line)' }}>
                <div style={{ fontSize: '11px', color: 'var(--muted)', fontWeight: 700 }}>CORRECT</div>
                <div style={{ fontSize: '24px', fontWeight: 800, color: 'var(--good)' }}>{attemptResult.correct} / {attemptResult.total_questions}</div>
              </div>
              <div style={{ padding: '14px', borderRadius: '10px', background: 'var(--surface2)', border: '1px solid var(--line)' }}>
                <div style={{ fontSize: '11px', color: 'var(--muted)', fontWeight: 700 }}>WRONG / SKIPPED</div>
                <div style={{ fontSize: '24px', fontWeight: 800, color: 'var(--crit)' }}>{attemptResult.incorrect} / {attemptResult.unanswered}</div>
              </div>
            </div>

            {attemptResult.weak_topics.length > 0 && (
              <div style={{ padding: '10px 14px', borderRadius: '8px', background: 'rgba(245, 158, 11, 0.12)', fontSize: '13px', color: 'var(--ink)' }}>
                <strong>Topics to Revise:</strong> {attemptResult.weak_topics.join(' · ')}
              </div>
            )}
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
            {attemptResult.breakdown.map((q: any, idx: number) => (
              <div key={q.id || idx} className="card" style={{ padding: '18px' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: '8px', marginBottom: '8px' }}>
                  <span className="badge" style={{ fontSize: '11px' }}>Question {q.question_number || idx + 1} · {q.topic_name}</span>
                  <span style={{
                    fontSize: '12px',
                    fontWeight: 700,
                    color: q.is_correct === true ? 'var(--good)' : q.is_correct === false ? 'var(--crit)' : 'var(--muted)'
                  }}>
                    {q.is_correct === true ? `✓ Correct (+${q.marks_awarded})` : q.is_correct === false ? `✗ Wrong (${q.marks_awarded})` : '• Unanswered (0)'}
                  </span>
                </div>
                <div style={{ fontWeight: 700, fontSize: '14px', marginBottom: '10px', color: 'var(--ink)' }}>
                  {q.question_text}
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', marginBottom: '10px' }}>
                  {(q.options || []).map((opt: string, oi: number) => {
                    const isAns = opt === q.correct_answer;
                    const isChosen = opt === q.chosen;
                    return (
                      <div
                        key={oi}
                        style={{
                          padding: '8px 12px',
                          borderRadius: '8px',
                          fontSize: '13px',
                          background: isAns ? 'rgba(27, 133, 83, 0.12)' : isChosen ? 'rgba(220, 38, 38, 0.1)' : 'var(--surface2)',
                          border: isAns ? '1px solid var(--good)' : isChosen ? '1px solid var(--crit)' : '1px solid var(--line)'
                        }}
                      >
                        <strong>{String.fromCharCode(65 + oi)}.</strong> {opt}
                        {isAns && <span style={{ float: 'right', color: 'var(--good)', fontWeight: 700, fontSize: '11px' }}>✓ Answer Key</span>}
                        {isChosen && !isAns && <span style={{ float: 'right', color: 'var(--crit)', fontWeight: 700, fontSize: '11px' }}>Your Choice</span>}
                      </div>
                    );
                  })}
                </div>
                {q.explanation && (
                  <div style={{ fontSize: '12.5px', color: 'var(--muted)', background: 'var(--surface2)', padding: '10px 12px', borderRadius: '8px' }}>
                    <strong>Explanation:</strong> {q.explanation}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      );
    }

    const currQ = questions[currentQIdx];
    const currKey = currQ ? (currQ.id || String(currentQIdx)) : '';
    const isFlagged = currQ ? flaggedIds.has(currKey) : false;

    return (
      <div className="view-container" style={{ padding: '20px', maxWidth: '1240px', margin: '0 auto' }}>
        <div className="card" style={{ padding: '14px 20px', marginBottom: '18px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px' }}>
          <div>
            <h2 style={{ margin: 0, fontSize: '18px', fontWeight: 800 }}>{attemptPaper.title || attemptPaper.paper_name}</h2>
            <div style={{ fontSize: '12px', color: 'var(--muted)', marginTop: '2px' }}>
              Subject: <strong>{attemptPaper.subject_name || 'Complete Syllabus'}</strong> &middot; Question {currentQIdx + 1} of {questions.length}
            </div>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px', flexWrap: 'wrap' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '6px', padding: '7px 12px', borderRadius: '8px', background: 'var(--surface2)', border: '1px solid var(--line)', fontWeight: 700, fontSize: '14px' }}>
              <Icon name="clock" size={15} /> {timerStr}
            </div>
            <button className="btn sm secondary" onClick={() => setAttemptPaper(null)}>Exit</button>
            <button className="btn sm primary" onClick={handleSubmitAttempt}>Submit Paper</button>
          </div>
        </div>

        <div className="responsive-split-aside-300" style={{ gap: '18px', alignItems: 'start' }}>
          {/* Question Area */}
          {currQ && (
            <div className="card" style={{ padding: '22px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: '8px', marginBottom: '12px' }}>
                <span className="badge">Q{currQ.question_number || currentQIdx + 1} &middot; {currQ.topic_name || 'Syllabus Topic'}</span>
                <button
                  className={`btn sm ${isFlagged ? 'primary' : 'secondary'}`}
                  onClick={() => setFlaggedIds(prev => {
                    const next = new Set(prev);
                    if (next.has(currKey)) next.delete(currKey);
                    else next.add(currKey);
                    return next;
                  })}
                >
                  {isFlagged ? '★ Flagged' : '☆ Flag for Review'}
                </button>
              </div>

              <div style={{ fontSize: '16px', fontWeight: 700, lineHeight: 1.55, marginBottom: '18px', color: 'var(--ink)' }}>
                {currQ.question_text}
              </div>

              <div style={{ display: 'flex', flexDirection: 'column', gap: '10px', marginBottom: '20px' }}>
                {(currQ.options || []).map((opt: string, oi: number) => {
                  const isSelected = attemptAnswers[currKey] === opt;
                  return (
                    <button
                      key={oi}
                      type="button"
                      onClick={() => setAttemptAnswers(prev => ({ ...prev, [currKey]: opt }))}
                      style={{
                        textAlign: 'left',
                        padding: '12px 14px',
                        borderRadius: '10px',
                        border: isSelected ? '2px solid var(--accent)' : '1px solid var(--line)',
                        background: isSelected ? 'rgba(10, 108, 158, 0.12)' : 'var(--surface2)',
                        color: 'var(--ink)',
                        fontSize: '14px',
                        fontWeight: isSelected ? 700 : 500,
                        cursor: 'pointer'
                      }}
                    >
                      <strong style={{ marginRight: '8px' }}>{String.fromCharCode(65 + oi)}.</strong> {opt}
                    </button>
                  );
                })}
              </div>

              <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: '10px', borderTop: '1px solid var(--line)', paddingTop: '14px' }}>
                <button
                  className="btn secondary"
                  disabled={currentQIdx === 0}
                  onClick={() => setCurrentQIdx(i => Math.max(0, i - 1))}
                >
                  &larr; Previous
                </button>
                <div style={{ display: 'flex', gap: '8px' }}>
                  {attemptAnswers[currKey] && (
                    <button
                      className="btn secondary"
                      onClick={() => setAttemptAnswers(prev => {
                        const copy = { ...prev };
                        delete copy[currKey];
                        return copy;
                      })}
                    >
                      Clear
                    </button>
                  )}
                  {currentQIdx < questions.length - 1 ? (
                    <button className="btn primary" onClick={() => setCurrentQIdx(i => i + 1)}>
                      Next Question &rarr;
                    </button>
                  ) : (
                    <button className="btn primary" onClick={handleSubmitAttempt}>
                      Finish &amp; Submit Paper
                    </button>
                  )}
                </div>
              </div>
            </div>
          )}

          {/* Question Palette */}
          <div className="card" style={{ padding: '16px' }}>
            <div style={{ fontSize: '13px', fontWeight: 800, marginBottom: '12px' }}>Question Palette ({Object.keys(attemptAnswers).length}/{questions.length} Answered)</div>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(5, minmax(0, 1fr))', gap: '8px' }}>
              {questions.map((q: any, idx: number) => {
                const k = q.id || String(idx);
                const answered = Boolean(attemptAnswers[k]);
                const flagged = flaggedIds.has(k);
                const active = idx === currentQIdx;
                return (
                  <button
                    key={k}
                    type="button"
                    onClick={() => setCurrentQIdx(idx)}
                    style={{
                      padding: '8px 4px',
                      borderRadius: '8px',
                      fontSize: '12px',
                      fontWeight: 700,
                      border: active ? '2px solid var(--accent)' : '1px solid var(--line)',
                      background: flagged ? 'rgba(245, 158, 11, 0.2)' : answered ? 'rgba(27, 133, 83, 0.18)' : 'var(--surface2)',
                      color: 'var(--ink)',
                      cursor: 'pointer'
                    }}
                  >
                    {idx + 1}
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="view-container" style={{ padding: '24px', maxWidth: '1280px', margin: '0 auto' }}>
      {/* Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '24px', flexWrap: 'wrap', gap: '16px' }}>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '13px', color: 'var(--muted)', marginBottom: '4px' }}>
            <button className="linkbtn" onClick={() => onNavigate('dashboard')}>
              Dashboard
            </button>
            <span>/</span>
            <span>Previous-Year Papers Library</span>
          </div>
          <h1 style={{ margin: 0, fontSize: '26px', fontWeight: 800 }}>
            Previous-Year Papers (PYP) Library
          </h1>
          <p style={{ margin: '4px 0 0', color: 'var(--muted)', fontSize: '14px' }}>
            Exam: <strong>{activeExam.exam_name}</strong> &middot; Complete syllabus subject papers with interactive attempt &amp; instant explanations.
          </p>
        </div>

        <div style={{ display: 'flex', gap: '10px', flexWrap: 'wrap' }}>
          <button className="btn" onClick={() => onNavigate('exam_trends')}>
            <Icon name="bar-chart" size={14} /> AI Trend Analyzer &rarr;
          </button>
          <button className="btn secondary" onClick={() => setShowGenSubjectModal(true)}>
            <Icon name="sparkles" size={14} /> Generate Subject Paper
          </button>
          <button className="btn primary" onClick={() => setShowUploadModal(true)}>
            <Icon name="upload" size={14} /> Add / Upload Paper
          </button>
        </div>
      </div>

      {/* Filter and Search Bar */}
      <div className="card" style={{ padding: '16px 20px', marginBottom: '24px', display: 'flex', flexWrap: 'wrap', gap: '14px', alignItems: 'center' }}>
        <div style={{ flex: '1 1 240px' }}>
          <input
            type="text"
            placeholder="Search papers by name, year, or source..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            style={{ width: '100%', borderRadius: '8px' }}
          />
        </div>

        <div style={{ display: 'flex', gap: '10px', flexWrap: 'wrap' }}>
          <select
            value={selectedYear}
            onChange={(e) => setSelectedYear(e.target.value)}
            style={{ padding: '8px 12px', borderRadius: '8px', background: 'var(--surface)', border: '1px solid var(--border)', color: 'var(--text)', fontSize: '13px' }}
          >
            <option value="all">All Years</option>
            <option value="2024">2024</option>
            <option value="2023">2023</option>
            <option value="2022">2022</option>
            <option value="2021">2021</option>
            <option value="2020">2020</option>
          </select>

          <select
            value={selectedType}
            onChange={(e) => setSelectedType(e.target.value)}
            style={{ padding: '8px 12px', borderRadius: '8px', background: 'var(--surface)', border: '1px solid var(--border)', color: 'var(--text)', fontSize: '13px' }}
          >
            <option value="all">All Paper Types</option>
            <option value="official">Official Verified Papers</option>
            <option value="sample">Official Sample Papers</option>
            <option value="practice">Community Practice Papers</option>
          </select>

          <select
            value={selectedVerification}
            onChange={(e) => setSelectedVerification(e.target.value)}
            style={{ padding: '8px 12px', borderRadius: '8px', background: 'var(--surface)', border: '1px solid var(--border)', color: 'var(--text)', fontSize: '13px' }}
          >
            <option value="all">All Verification</option>
            <option value="verified">Verified Official</option>
            <option value="community">Community Contributed</option>
          </select>
        </div>
      </div>

      {/* Papers Grid */}
      {loading ? (
        <div style={{ textAlign: 'center', padding: '60px 0', color: 'var(--muted)' }}>
          Loading previous-year question papers...
        </div>
      ) : filteredPapers.length === 0 ? (
        <div className="card" style={{ padding: '48px 24px', textAlign: 'center' }}>
          <Icon name="file-text" size={48} />
          <h3 style={{ marginTop: '16px' }}>No Previous-Year Papers Found</h3>
          <p style={{ color: 'var(--muted)', maxWidth: '480px', margin: '8px auto 20px' }}>
            Add official past papers for <strong>{activeExam.exam_name}</strong> to unlock AI frequency analysis and trend predictions.
          </p>
          <button className="btn primary" onClick={() => setShowUploadModal(true)}>
            <Icon name="upload" size={14} /> Add First Paper
          </button>
        </div>
      ) : (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(360px, 1fr))', gap: '20px' }}>
          {filteredPapers.map(paper => (
            <div
              key={paper.id}
              className="card"
              style={{
                padding: '22px',
                borderRadius: '14px',
                display: 'flex',
                flexDirection: 'column',
                justifyContent: 'space-between',
                transition: 'transform 0.2s ease'
              }}
            >
              <div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '10px' }}>
                  <span className="badge" style={{ fontSize: '12px', fontWeight: 700, background: 'rgba(62, 123, 224, 0.15)', color: 'var(--primary)' }}>
                    {paper.year} Examination
                  </span>
                  <span
                    className={`pill ${paper.verification_status === 'verified' ? 'good' : ''}`}
                    style={{ fontSize: '10.5px' }}
                  >
                    {paper.verification_status === 'verified' ? '✓ Verified Official' : 'Community Practice'}
                  </span>
                </div>

                <h3 style={{ margin: '0 0 8px', fontSize: '17px', fontWeight: 700, color: 'var(--text)' }}>
                  {paper.title || paper.paper_name}
                </h3>

                <div style={{ fontSize: '12.5px', color: 'var(--muted)', marginBottom: '14px' }}>
                  Source: <strong>{paper.source}</strong> &middot; {paper.subject_name || 'All Subjects'}
                </div>

                <div style={{ display: 'flex', gap: '14px', fontSize: '12px', color: 'var(--muted)', padding: '10px', background: 'var(--bg)', borderRadius: '8px', marginBottom: '16px' }}>
                  <div>
                    <span style={{ fontWeight: 600, color: 'var(--text)' }}>{paper.question_count || paper.total_questions || 50}</span> Questions
                  </div>
                  <div>&middot;</div>
                  <div>
                    <span style={{ fontWeight: 600, color: 'var(--text)' }}>{paper.duration_minutes || 120}</span> Mins
                  </div>
                  <div>&middot;</div>
                  <div>
                    Max Marks: <span style={{ fontWeight: 600, color: 'var(--text)' }}>{paper.total_marks || 100}</span>
                  </div>
                </div>
              </div>

              <div style={{ display: 'flex', gap: '8px', borderTop: '1px solid var(--border)', paddingTop: '14px' }}>
                <button
                  className="btn sm"
                  style={{ flex: 1 }}
                  onClick={() => handleOpenDetail(paper.id)}
                >
                  <Icon name="eye" size={14} /> Review Questions
                </button>
                <button
                  className="btn sm primary"
                  style={{ flex: 1 }}
                  disabled={attemptLoadingId === paper.id}
                  onClick={() => handleStartAttempt(paper)}
                >
                  <Icon name="play" size={14} /> {attemptLoadingId === paper.id ? 'Generating Questions...' : 'Attempt Paper'}
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Review Questions / Attempt Modal */}
      {viewDetailModal && (
        <div className="overlay" onClick={(e) => { if (e.target === e.currentTarget) setViewDetailModal(false); }}>
          <div className="modal" style={{ maxWidth: '820px', maxHeight: '85vh', display: 'flex', flexDirection: 'column' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '16px' }}>
              <div>
                <h2 style={{ margin: 0, fontSize: '20px' }}>
                  {selectedPaper?.title || selectedPaper?.paper_name || 'Paper Details'}
                </h2>
                <div style={{ fontSize: '12px', color: 'var(--muted)', marginTop: '2px' }}>
                  Year {selectedPaper?.year} &middot; {selectedPaper?.questions?.length || 0} Questions Loaded
                </div>
              </div>
              <button className="linkbtn" onClick={() => setViewDetailModal(false)}><Icon name="x" size={18} /></button>
            </div>

            {detailLoading ? (
              <div style={{ textAlign: 'center', padding: '40px', color: 'var(--muted)' }}>
                Loading paper questions and answer keys...
              </div>
            ) : selectedPaper?.questions?.length === 0 ? (
              <div style={{ padding: '30px', textAlign: 'center', color: 'var(--muted)' }}>
                <div>No questions extracted yet for this paper.</div>
                <button
                  className="btn primary"
                  style={{ marginTop: '14px' }}
                  disabled={regeneratingId === selectedPaper?.id}
                  onClick={() => handleRegenerateQuestions(selectedPaper)}
                >
                  <Icon name="sparkles" size={14} /> {regeneratingId === selectedPaper?.id ? 'Generating Complete Subject Paper...' : 'Generate Complete Subject Questions'}
                </button>
              </div>
            ) : (
              <div style={{ flex: 1, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: '16px', paddingRight: '6px' }}>
                {selectedPaper?.questions?.map((q: any, i: number) => (
                  <div key={q.id || i} style={{ background: 'var(--bg)', borderRadius: '10px', padding: '16px', border: '1px solid var(--border)' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '8px' }}>
                      <span className="badge" style={{ fontSize: '11px' }}>Question {q.question_number || i + 1}</span>
                      <span style={{ fontSize: '12px', color: 'var(--muted)' }}>{q.topic_name || 'General'}</span>
                    </div>
                    <div style={{ fontWeight: 600, fontSize: '14px', marginBottom: '12px' }}>
                      {q.question_text}
                    </div>

                    <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', marginBottom: '12px' }}>
                      {q.options?.map((opt: string, optIdx: number) => (
                        <div
                          key={optIdx}
                          style={{
                            padding: '8px 12px',
                            borderRadius: '6px',
                            background: opt === q.correct_answer ? 'rgba(46, 204, 113, 0.12)' : 'var(--surface)',
                            border: opt === q.correct_answer ? '1px solid #2ecc71' : '1px solid var(--border)',
                            fontSize: '13px'
                          }}
                        >
                          <span style={{ fontWeight: 600, marginRight: '8px' }}>
                            {String.fromCharCode(65 + optIdx)}.
                          </span>
                          {opt}
                          {opt === q.correct_answer && (
                            <span style={{ float: 'right', color: '#27ae60', fontWeight: 700, fontSize: '11px' }}>
                              ✓ Answer Key
                            </span>
                          )}
                        </div>
                      ))}
                    </div>

                    {q.explanation && (
                      <div style={{ fontSize: '12px', color: 'var(--muted)', background: 'var(--surface)', padding: '8px 12px', borderRadius: '6px' }}>
                        <strong>Explanation:</strong> {q.explanation}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}

            <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: '10px', marginTop: '16px', borderTop: '1px solid var(--border)', paddingTop: '12px' }}>
              <button
                className="btn secondary"
                disabled={!selectedPaper || regeneratingId === selectedPaper?.id}
                onClick={() => selectedPaper && handleRegenerateQuestions(selectedPaper)}
              >
                <Icon name="refresh" size={14} /> {regeneratingId === selectedPaper?.id ? 'Regenerating...' : 'Regenerate Subject Questions'}
              </button>
              <div style={{ display: 'flex', gap: '10px' }}>
                <button
                  className="btn primary"
                  disabled={!selectedPaper || detailLoading}
                  onClick={() => selectedPaper && handleStartAttempt(selectedPaper)}
                >
                  <Icon name="play" size={14} /> Attempt Paper
                </button>
                <button className="btn" onClick={() => setViewDetailModal(false)}>Close</button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Add Paper Modal */}
      {showUploadModal && (
        <div className="overlay" onClick={(e) => { if (e.target === e.currentTarget) setShowUploadModal(false); }}>
          <div className="modal" style={{ maxWidth: '520px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '16px' }}>
              <h2 style={{ margin: 0, fontSize: '20px' }}>Register Previous-Year Paper</h2>
              <button className="linkbtn" onClick={() => setShowUploadModal(false)}><Icon name="x" size={18} /></button>
            </div>

            <form onSubmit={handleCreatePaper} style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
              <label style={{ display: 'flex', flexDirection: 'column', gap: '6px', fontSize: '13px', fontWeight: 600 }}>
                Paper Title
                <input
                  required
                  placeholder="e.g. Math Complete Paper / UGC NET Dec 2023"
                  value={uploadTitle}
                  onChange={(e) => setUploadTitle(e.target.value)}
                />
              </label>

              <label style={{ display: 'flex', flexDirection: 'column', gap: '6px', fontSize: '13px', fontWeight: 600 }}>
                Subject (Generates complete syllabus questions for this subject)
                <select
                  value={uploadSubject}
                  onChange={(e) => setUploadSubject(e.target.value)}
                  style={{ padding: '8px', borderRadius: '8px', background: 'var(--surface)', border: '1px solid var(--border)', color: 'var(--text)' }}
                >
                  <option value="All Subjects">All Subjects (Match Paper Title / Full Exam)</option>
                  {examSubjects.map(s => (
                    <option key={s} value={s}>{s}</option>
                  ))}
                </select>
              </label>

              <div className="responsive-2col">
                <label style={{ display: 'flex', flexDirection: 'column', gap: '6px', fontSize: '13px', fontWeight: 600 }}>
                  Examination Year
                  <input
                    type="number"
                    required
                    min={2000}
                    max={2030}
                    value={uploadYear}
                    onChange={(e) => setUploadYear(parseInt(e.target.value))}
                  />
                </label>

                <label style={{ display: 'flex', flexDirection: 'column', gap: '6px', fontSize: '13px', fontWeight: 600 }}>
                  Paper Type
                  <select
                    value={uploadPaperType}
                    onChange={(e) => setUploadPaperType(e.target.value)}
                    style={{ padding: '8px', borderRadius: '8px', background: 'var(--surface)', border: '1px solid var(--border)', color: 'var(--text)' }}
                  >
                    <option value="official">Official Exam Paper</option>
                    <option value="sample">Official Sample Paper</option>
                    <option value="practice">Model Practice Paper</option>
                  </select>
                </label>
              </div>

              <label style={{ display: 'flex', flexDirection: 'column', gap: '6px', fontSize: '13px', fontWeight: 600 }}>
                Official Source / Examination Board
                <input
                  required
                  placeholder="e.g. National Testing Agency (NTA), UPSC, SSC"
                  value={uploadSource}
                  onChange={(e) => setUploadSource(e.target.value)}
                />
              </label>

              <div className="responsive-2col">
                <label style={{ display: 'flex', flexDirection: 'column', gap: '6px', fontSize: '13px', fontWeight: 600 }}>
                  Duration (Minutes)
                  <input
                    type="number"
                    value={uploadDuration}
                    onChange={(e) => setUploadDuration(parseInt(e.target.value))}
                  />
                </label>

                <label style={{ display: 'flex', flexDirection: 'column', gap: '6px', fontSize: '13px', fontWeight: 600 }}>
                  Total Questions
                  <input
                    type="number"
                    value={uploadQuestionsCount}
                    onChange={(e) => setUploadQuestionsCount(parseInt(e.target.value))}
                  />
                </label>
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px', marginTop: '10px' }}>
                <button type="button" className="btn" onClick={() => setShowUploadModal(false)} disabled={creatingPaper}>Cancel</button>
                <button type="submit" className="btn primary" disabled={creatingPaper}>
                  {creatingPaper ? 'Generating Subject Questions...' : 'Add & Generate Questions'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Generate Complete Syllabus Question Paper for Subject Modal */}
      {showGenSubjectModal && (
        <div className="overlay" onClick={(e) => { if (e.target === e.currentTarget && !generatingPaper) setShowGenSubjectModal(false); }}>
          <div className="modal" style={{ maxWidth: '480px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '16px' }}>
              <h2 style={{ margin: 0, fontSize: '20px' }}>Generate Complete Syllabus Subject Paper</h2>
              <button className="linkbtn" onClick={() => !generatingPaper && setShowGenSubjectModal(false)}><Icon name="x" size={18} /></button>
            </div>

            <form onSubmit={handleGenerateSubjectPaper} style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
              <label style={{ display: 'flex', flexDirection: 'column', gap: '6px', fontSize: '13px', fontWeight: 600 }}>
                Select Subject
                {examSubjects.length > 0 ? (
                  <select
                    value={genSubject}
                    onChange={(e) => setGenSubject(e.target.value)}
                    required
                    style={{ padding: '9px', borderRadius: '8px', background: 'var(--surface)', border: '1px solid var(--border)', color: 'var(--text)' }}
                  >
                    {examSubjects.map(s => (
                      <option key={s} value={s}>{s}</option>
                    ))}
                  </select>
                ) : (
                  <input
                    required
                    placeholder="e.g. Math, Physics, Computer Science"
                    value={genSubject}
                    onChange={(e) => setGenSubject(e.target.value)}
                  />
                )}
              </label>

              <div className="responsive-2col">
                <label style={{ display: 'flex', flexDirection: 'column', gap: '6px', fontSize: '13px', fontWeight: 600 }}>
                  Total Questions
                  <input
                    type="number"
                    min={5}
                    max={50}
                    value={genNumQuestions}
                    onChange={(e) => setGenNumQuestions(parseInt(e.target.value) || 25)}
                  />
                </label>
                <label style={{ display: 'flex', flexDirection: 'column', gap: '6px', fontSize: '13px', fontWeight: 600 }}>
                  Duration (Mins)
                  <input
                    type="number"
                    min={15}
                    max={240}
                    value={genDuration}
                    onChange={(e) => setGenDuration(parseInt(e.target.value) || 90)}
                  />
                </label>
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px', marginTop: '10px' }}>
                <button type="button" className="btn" onClick={() => setShowGenSubjectModal(false)} disabled={generatingPaper}>Cancel</button>
                <button type="submit" className="btn primary" disabled={generatingPaper}>
                  {generatingPaper ? 'Generating Complete Paper...' : 'Generate & Attempt Paper'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};


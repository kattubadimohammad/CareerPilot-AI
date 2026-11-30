"""Tests for Interview Coach."""
import pytest
from src.interview_coach import InterviewCoach


def test_get_questions_for_role():
    coach = InterviewCoach()
    questions = coach.get_questions_for_role("Backend Engineer", count=3)
    assert len(questions) == 3
    assert any("API" in q["question"] or "database" in q["question"].lower() for q in questions)


def test_evaluate_answer_deterministic_brief():
    coach = InterviewCoach()
    evaluation = coach.evaluate_answer_deterministic(
        question="How do you handle API scaling?",
        user_answer="I use Redis cache.",
        role="Backend Engineer",
    )
    assert evaluation["overall_score"] < 40
    assert any("too brief" in f.lower() for f in evaluation["feedback"])


def test_evaluate_answer_deterministic_star():
    coach = InterviewCoach()
    user_answer = (
        "At my previous company, our payment microservice experienced sudden 5x traffic surges during holiday sales. "
        "My task was to eliminate the database timeouts causing transaction failures. "
        "I implemented Redis caching for user sessions and added an asynchronous Kafka queue for billing workers. "
        "As a result, API response latency decreased by 45% and system uptime remained at 99.99% throughout peak week."
    )
    evaluation = coach.evaluate_answer_deterministic(
        question="Describe a scenario where you optimized API performance under heavy load.",
        user_answer=user_answer,
        role="Backend Engineer",
    )
    assert evaluation["overall_score"] >= 75
    assert evaluation["star_analysis"]["situation"] is True
    assert evaluation["star_analysis"]["action"] is True
    assert evaluation["star_analysis"]["result"] is True
    assert evaluation["is_ai_generated"] is False


def test_explicit_star_headings_are_detected():
    answer = (
        "Situation: A service needed to handle unpredictable traffic. "
        "Task: My goal was to protect availability. "
        "Action: I designed caching, a queue, rate limits, and load shedding. "
        "Result: The design was validated with load tests and monitored for latency."
    )
    result = InterviewCoach.evaluate_answer_deterministic(
        "Describe a time you designed a service.", answer, "Backend Engineer"
    )
    assert all(result["star_analysis"].values())


def test_hypothetical_design_is_not_penalized_for_missing_past_experience():
    answer = (
        "I would use a load balancer and pre-warmed capacity because autoscaling "
        "takes time. Redis would cache frequent reads, while a message queue would "
        "buffer background writes. I would apply rate limits and graceful load "
        "shedding, then validate p95 and p99 latency with staged load tests."
    )
    result = InterviewCoach.evaluate_answer_deterministic(
        "How would you design an API for sudden traffic spikes?", answer, "Backend Engineer"
    )
    assert result["completeness_score"] >= 75


def test_experience_feedback_does_not_suggest_fabricated_metrics():
    answer = (
        "I have not personally handled a major production outage. If I encountered "
        "one, I would inspect alerts, logs, traces, and recent deployments, isolate "
        "the failing dependency, communicate impact, and coordinate a rollback. "
        "After recovery, I would document the cause and add regression tests."
    )
    result = InterviewCoach.evaluate_answer_deterministic(
        "Describe a major production outage you investigated.", answer, "Backend Engineer"
    )
    assert any("hypothetical" in item.lower() for item in result["feedback"])
    assert not any("30%" in item or "zero downtime" in item.lower() for item in result["feedback"])

def test_interview_completion_requires_every_answer_and_evaluation():
    questions = [{"question": "Q1"}, {"question": "Q2"}]
    answers = {"0": "A complete answer", "1": "Second answer"}
    evaluations = {"0": {"overall_score": 80}, "1": {"overall_score": 90}}

    assert InterviewCoach.is_interview_complete(questions, answers, evaluations)
    assert not InterviewCoach.is_interview_complete(questions, {"0": "A complete answer"}, evaluations)
    assert not InterviewCoach.is_interview_complete(questions, answers, {"0": evaluations["0"]})
    assert not InterviewCoach.is_interview_complete(questions, {"0": " ", "1": "Second answer"}, evaluations)
    assert not InterviewCoach.is_interview_complete([], {}, {})
    assert not InterviewCoach.is_interview_complete(questions, answers, evaluations, {"0": "A complete answer", "1": "Old answer"})
    assert not InterviewCoach.is_interview_complete(questions, answers, {"0": {"overall_score": 101}, "1": evaluations["1"]})

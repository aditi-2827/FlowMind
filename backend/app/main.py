from fastapi import FastAPI, Depends, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel
from sqlalchemy.orm import Session
from .database import Base, engine, get_db
from .models import Employee, AuditLog
from .auth import hash_password, verify_password, create_access_token, get_current_employee, require_admin
from .routers.workflow import router as workflow_router
from .routers.tasks import router as tasks_router
from .routers.analytics import router as analytics_router
from .schemas import EmployeeOut, UserProfile

Base.metadata.create_all(bind=engine)

app = FastAPI(title="FlowMind API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173", "http://127.0.0.1:5173",
        "http://localhost:3000", "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(tasks_router)
app.include_router(workflow_router)
app.include_router(analytics_router)

class SignupRequest(BaseModel):
    username: str
    full_name: str
    password: str
    skill_tier: str = "intermediate"

@app.get("/")
def health_check():
    return {"status": "FlowMind Backend Active", "module": "Module 6 - Auth & Audit Trail"}

@app.post("/auth/signup", status_code=201)
def signup(payload: SignupRequest, db: Session = Depends(get_db)):
    if db.query(Employee).filter(Employee.username == payload.username).first():
        raise HTTPException(status_code=400, detail="Username already exists")

    emp = Employee(
        username=payload.username,
        full_name=payload.full_name,
        role="employee",
        skill_tier=payload.skill_tier,
        hashed_password=hash_password(payload.password),
    )
    db.add(emp)
    db.add(AuditLog(event_type="USER_SIGNUP", actor=payload.username, details="Registered as employee"))
    db.commit()
    return {"message": "Employee registered successfully", "username": emp.username}

@app.post("/auth/login")
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    emp = db.query(Employee).filter(Employee.username == form_data.username).first()
    if not emp or not verify_password(form_data.password, emp.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    token = create_access_token({"sub": emp.username, "role": emp.role})
    db.add(AuditLog(event_type="USER_LOGIN", actor=emp.username, details="JWT access token issued"))
    db.commit()
    return {"access_token": token, "token_type": "bearer", "role": emp.role,
            "username": emp.username, "full_name": emp.full_name}


@app.get("/auth/me", response_model=UserProfile)
def current_profile(current_emp: Employee = Depends(get_current_employee)):
    return current_emp

@app.get("/employees/me")
def get_my_profile(current_emp: Employee = Depends(get_current_employee)):
    return {
        "username": current_emp.username,
        "full_name": current_emp.full_name,
        "role": current_emp.role,
        "skill_tier": current_emp.skill_tier,
        "daily_cognitive_load": current_emp.daily_cognitive_load,
    }

@app.get("/employees", response_model=list[EmployeeOut])
def list_employees(
    current_emp: Employee = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return db.query(Employee).filter(Employee.role != "admin").order_by(Employee.id).all()


@app.get("/audit-logs")
def list_audit_logs(
    current_emp: Employee = Depends(require_admin),
    db: Session = Depends(get_db),
    limit: int = Query(50, ge=1, le=200),
):
    return db.query(AuditLog).order_by(AuditLog.timestamp.desc(), AuditLog.id.desc()).limit(limit).all()

"""Strict learning requests use the existing durable calculation service."""
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from fastapi import APIRouter,Request,HTTPException
from web_api.schemas import Cell, InputError
from web_api.workspace_routes import Rows
from core.exact_numbers import parse_exact

router=APIRouter()
class StudyRequest(BaseModel):
    model_config=ConfigDict(strict=True,extra='forbid')
    task:Literal['comparison','composition','invertibility','method','sensitivity','trend']
    a:Rows
    other:Rows|None=None
    vector:Annotated[list[Cell],Field(min_length=2,max_length=2)]|None=None
    row:Annotated[int,Field(ge=0,le=19)]|None=None
    column:Annotated[int,Field(ge=0,le=19)]|None=None
    delta:Cell|None=None
    rhs:Annotated[list[Cell],Field(min_length=1,max_length=20)]|None=None
    lower:Cell|None=None
    upper:Cell|None=None
    generation:Annotated[int,Field(ge=0,le=2**53-1)]=0

    @model_validator(mode='after')
    def shape(self):
        for rows in (self.a,self.other):
            if rows is not None and any(len(row)!=len(rows[0]) for row in rows):raise ValueError('Each matrix must have a consistent column count.')
        if self.task in ('comparison','composition'):
            if self.other is None:raise ValueError('Enter the second matrix.')
        elif self.other is not None:raise ValueError('This study takes one matrix.')
        if self.task in ('method','composition'):
            if len(self.a)!=2 or len(self.a[0])!=2:raise ValueError('This demonstration needs a 2 × 2 matrix A.')
        if self.task=='composition':
            if len(self.other)!=2 or len(self.other[0])!=2 or self.vector is None:raise ValueError('Enter a 2 × 2 second matrix and a two-coordinate vector.')
        elif self.vector is not None:raise ValueError('Only composition takes a demonstration vector.')
        if self.task in ('sensitivity','trend'):
            if len(self.a)!=len(self.a[0]):raise ValueError('Sensitivity of the inverse requires square A.')
            if self.row is None or self.column is None or self.row>=len(self.a) or self.column>=len(self.a[0]) or (self.task=='sensitivity' and self.delta is None) or self.rhs is None or len(self.rhs)!=len(self.a):raise ValueError('Select an entry, enter its change, and supply one fixed B value per row.')
        elif any(v is not None for v in (self.row,self.column,self.delta,self.rhs)):raise ValueError('Entry changes and B belong to the sensitivity study.')
        if self.task=='trend':
            if len(self.a)>5 or self.lower is None or self.upper is None or self.delta is not None:raise ValueError('Trend requires square A up to 5 x 5, a lower and upper change, and no single delta.')
        elif self.lower is not None or self.upper is not None:raise ValueError('Interval bounds belong to the trend study.')
        return self

    def validate_values(self):
        for field,rows in [('a',self.a),('other',self.other or []),('vector',[self.vector] if self.vector else []),('rhs',[self.rhs] if self.rhs else []),('delta',[[self.delta]] if self.delta is not None else []),('lower',[[self.lower]] if self.lower is not None else []),('upper',[[self.upper]] if self.upper is not None else [])]:
            for r,row in enumerate(rows):
                for c,value in enumerate(row):
                    try:parse_exact(value)
                    except (ValueError,TypeError,ArithmeticError) as exc:raise InputError(f'{field} row {r+1}, column {c+1}: {exc}',field,r,c) from exc

@router.post('/api/study/jobs',status_code=202)
def start(data:StudyRequest,request:Request):
    try:
        data.validate_values()
        kwargs={'idempotency_key':request.headers.get('Idempotency-Key','')[:128] or None} if request.app.state.public_config[0] else {}
        return request.app.state.jobs.start(data.model_dump(exclude_none=True),'study',**kwargs).status()
    except InputError as exc:raise HTTPException(422,exc.detail) from exc
    except RuntimeError as exc:raise HTTPException(409,{'code':'busy','message':str(exc)}) from exc

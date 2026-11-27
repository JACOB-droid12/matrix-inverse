"""Exact settled coordinates for the two-dimensional transformation view."""
from fractions import Fraction
from core.exact_numbers import parse_exact, check_rational_complexity
from web_api.serialization import exact

def transformation(data):
    if type(data) is not dict or set(data)!={'a','vector'}:
        raise ValueError('Provide a 2×2 matrix and a vector with two entries.')
    a,vector=data['a'],data['vector']
    if type(a) is not list or len(a)!=2 or any(type(row) is not list or len(row)!=2 for row in a) or type(vector) is not list or len(vector)!=2:
        raise ValueError('Transformation view supports a 2×2 matrix and a two-entry vector.')
    def number(v):
        if type(v) is not str or len(v)>256: raise ValueError('Use bounded exact-number text for coordinates.')
        return parse_exact(v)
    a=[[number(v) for v in row] for row in a];v=[number(x) for x in vector]
    def apply(matrix,v):return [check_rational_complexity(sum((check_rational_complexity(x*y) for x,y in zip(row,v)),Fraction(0))) for row in matrix]
    det=check_rational_complexity(a[0][0]*a[1][1]-a[0][1]*a[1][0])
    inverse=None if not det else [[check_rational_complexity(a[1][1]/det),check_rational_complexity(-a[0][1]/det)],[check_rational_complexity(-a[1][0]/det),check_rational_complexity(a[0][0]/det)]]
    points=[[Fraction(x),Fraction(y)] for x,y in [(0,0),(1,0),(1,1),(0,1)]]
    transformed=apply(a,v)
    wire=lambda values:[exact(x) for x in values]
    return {'determinant':exact(det),'invertible':bool(det),'vector':wire(v),'transformed':wire(transformed),
        'returned':None if inverse is None else wire(apply(inverse,transformed)),
        'basis':[wire(apply(a,[Fraction(1),Fraction(0)])),wire(apply(a,[Fraction(0),Fraction(1)]))],
        'square':[wire(apply(a,p)) for p in points]}

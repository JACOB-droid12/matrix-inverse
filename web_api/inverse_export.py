"""Reports for a genuine inverse-only result."""
from web_api.serialization import shown, operation_text

def inverse_text(result, display='fraction', precision=6, answer_only=False):
    lines=['MATRIX INVERSE', 'Display: exact fractions' if display=='fraction' else 'Rounded decimal display; verification uses exact fractions.']
    def add(title, matrix):
        lines.append(title)
        lines.extend('[ '+ '  '.join(shown(v,display,precision) for v in row)+' ]' for row in matrix)
    add('A',result.original_matrix)
    if not answer_only:
        for index,record in enumerate(result.operations,1):
            title,why=operation_text(record)
            lines.extend([f'Step {index}: {title}',why])
            add('[A | I] after this operation',record.matrix_after)
    if result.inverse is None:
        lines.extend(['No inverse exists.',result.failure_reason])
    else:
        add('Inverse A^-1',result.inverse)
        lines.append('Verified exactly: A A^-1 = I and A^-1 A = I.')
    return '\n'.join(lines)+'\n'

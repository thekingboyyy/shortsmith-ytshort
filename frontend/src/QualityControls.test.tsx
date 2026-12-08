import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { QualityControls, defaultQuality } from './QualityControls';

describe('quality choices', () => {
  it('clamps the duration when the maximum changes', () => {
    const onDuration = vi.fn(); const onChange = vi.fn();
    render(<QualityControls value={defaultQuality} duration={45} onDuration={onDuration} onChange={onChange} disabled={false}/>);
    fireEvent.change(screen.getByLabelText('Maximum seconds'), { target: { value: '35' } });
    expect(onDuration).toHaveBeenCalledWith(35);
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ max_duration: 35 }));
  });
  it('keeps metadata opt-in and disables controls during upload', () => {
    render(<QualityControls value={defaultQuality} duration={45} onDuration={vi.fn()} onChange={vi.fn()} disabled/>);
    expect(screen.getByLabelText('Suggest publishing metadata with optional LLM')).not.toBeChecked();
    expect(screen.getByLabelText('Whisper model')).toBeDisabled();
  });
});

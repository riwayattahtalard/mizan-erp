import React, { useRef } from 'react'

/**
 * Zone de signature manuscrite (souris ou doigt) → PNG en base64.
 *
 * Le tracé est capté en coordonnées CSS et redimensionné vers la résolution
 * réelle du canvas : sans ce facteur d'échelle, la signature se dessine
 * décalée dès que la largeur affichée diffère de la largeur du canvas — ce qui
 * est le cas de tout écran de téléphone.
 */
const WIDTH = 600
const HEIGHT = 200

const SignaturePad: React.FC<{
  onReady: (dataUrl: string | null) => void
  className?: string
}> = ({ onReady, className = '' }) => {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const drawing = useRef(false)

  const position = (event: React.PointerEvent) => {
    const canvas = canvasRef.current!
    const rect = canvas.getBoundingClientRect()
    return {
      x: (event.clientX - rect.left) * (canvas.width / rect.width),
      y: (event.clientY - rect.top) * (canvas.height / rect.height),
    }
  }

  const start = (event: React.PointerEvent) => {
    drawing.current = true
    canvasRef.current!.setPointerCapture(event.pointerId)
    const ctx = canvasRef.current!.getContext('2d')!
    const point = position(event)
    ctx.beginPath()
    ctx.moveTo(point.x, point.y)
  }

  const move = (event: React.PointerEvent) => {
    if (!drawing.current) return
    const canvas = canvasRef.current!
    const ctx = canvas.getContext('2d')!
    const point = position(event)
    ctx.lineTo(point.x, point.y)
    ctx.strokeStyle = '#111827'
    ctx.lineWidth = 2.5
    ctx.lineCap = 'round'
    ctx.lineJoin = 'round'
    ctx.stroke()
    onReady(canvas.toDataURL('image/png'))
  }

  const end = () => { drawing.current = false }

  const clear = () => {
    const canvas = canvasRef.current!
    canvas.getContext('2d')!.clearRect(0, 0, canvas.width, canvas.height)
    onReady(null)
  }

  return (
    <div className={className}>
      <canvas
        ref={canvasRef}
        width={WIDTH}
        height={HEIGHT}
        onPointerDown={start}
        onPointerMove={move}
        onPointerUp={end}
        onPointerCancel={end}
        className="w-full touch-none rounded-md border border-dashed border-gray-300 bg-gray-50"
      />
      <button
        type="button" onClick={clear}
        className="mt-1 text-xs text-gray-500 hover:text-gray-700"
      >
        Effacer
      </button>
    </div>
  )
}

export default SignaturePad
